"""Render the animated explainers (frame strips) for the Mako panel's tooltips, from the real tools.

Each clip: a small demo part, the real Mako operator (or, for tools that only run with the mouse in a 3D view, the
same module function the tool calls when you let go), before → after or a setting sweeping, a slow orbit.
12 frames of 240 × 150 (the tooltip shows 224 × 140 at UI scale 1, 8 fps), Workbench, studio light, the panel's dark
background, 64-colour PNG.

Run headless (Blender as the `bpy` module):
    python3 make_explainers.py                      # every clip
    python3 make_explainers.py --only bevel align   # clips whose key contains any of these words
    python3 make_explainers.py --keys modpro_sharpen modpro_finish   # exactly these keys
    python3 make_explainers.py --list               # the keys it can make
    python3 make_explainers.py --shard 1/3          # a third of them (run 1/3, 2/3, 3/3 side by side)
    MAKO_ROOT=/path/with/modpro  MAKO_OUT=/some/dir   (defaults: the folder above tools/, the add-on's explainers/)
"""

import math
import os
import sys
import json
import traceback

ROOT = os.environ.get("MAKO_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import bmesh  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import modpro  # noqa: E402

modpro.register()
from modpro import explainers as EX  # noqa: E402

W, H, FRAMES, HOLD = 240, 150, 12, 4          # HOLD: frames of "before" ahead of the change
OUT = os.environ.get("MAKO_OUT", EX.DIR)
TMP = "/tmp/mp_exp"
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)
C = bpy.context

BLUE, GREY, ORANGE, STEEL = (0.25, 0.5, 1.0), (0.62, 0.64, 0.68), (1.0, 0.55, 0.15), (0.7, 0.72, 0.76)
RED, GREEN, CYAN, MAGENTA, YELLOW = (0.95, 0.2, 0.25), (0.45, 0.85, 0.1), (0.2, 0.85, 1.0), (0.95, 0.3, 0.9), (1, 0.85, 0.2)
DARK = (0.16, 0.17, 0.19)


# ---------------------------------------------------------------------------- scene

def reset():
    if C.object is not None and C.object.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except RuntimeError:
            pass
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for coll in (bpy.data.meshes, bpy.data.curves, bpy.data.lattices, bpy.data.node_groups):
        for d in list(coll):
            if d.users == 0:
                try:
                    coll.remove(d)
                except (RuntimeError, ReferenceError):
                    pass
    scn = C.scene
    scn.cursor.location = (0, 0, 0)
    scn.cursor.rotation_euler = (0, 0, 0)
    scn.render.engine = 'BLENDER_WORKBENCH'
    scn.display.render_aa = '16'
    sh = scn.display.shading
    sh.light = 'STUDIO'
    sh.color_type = 'MATERIAL'
    sh.show_cavity = True
    sh.cavity_type = 'BOTH'
    sh.show_object_outline = True
    sh.object_outline_color = (0.05, 0.05, 0.06)
    sh.background_type = 'VIEWPORT'
    sh.background_color = (0.055, 0.058, 0.066)
    sh.show_backface_culling = False
    sh.show_xray = False
    scn.render.film_transparent = False
    scn.render.resolution_x, scn.render.resolution_y = W, H
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = 'PNG'
    return scn


def mat(name, col, alpha=1.0):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.diffuse_color = (*col, alpha)
    m.roughness = 0.4
    return m


def paint(obj, col=BLUE, slot=None):
    """Give obj one colour (slot=None) or put col in material slot `slot`."""
    if obj is None or obj.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE'}:
        return obj
    m = mat("c%.2f_%.2f_%.2f" % col, col)
    if slot is None:
        obj.data.materials.clear()
        obj.data.materials.append(m)
    else:
        while len(obj.data.materials) <= slot:
            obj.data.materials.append(m)
        obj.data.materials[slot] = m
    return obj


def objmode():
    if C.object is not None and C.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')


def editmode(o):
    objmode()
    select(o)
    bpy.ops.object.mode_set(mode='EDIT')
    return bmesh.from_edit_mesh(o.data)


def select(*objs, active=None):
    objmode()
    for x in C.view_layer.objects:
        x.select_set(False)
    for o in objs:
        o.select_set(True)
    C.view_layer.objects.active = active or (objs[-1] if objs else None)


def sel_faces(o, pred, mode='FACE'):
    """Edit Mode on o with the faces where pred(face) is true selected."""
    bm = editmode(o)
    bpy.ops.mesh.select_mode(type=mode)
    for f in bm.faces:
        f.select_set(False)
    for f in bm.faces:
        if pred(f):
            f.select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data)
    return bm


def sel_edges(o, pred):
    bm = editmode(o)
    bpy.ops.mesh.select_mode(type='EDGE')
    for f in bm.faces:
        f.select_set(False)
    for e in bm.edges:
        e.select_set(False)
    for e in bm.edges:
        if pred(e):
            e.select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data)
    return bm


def sel_verts(o, pred):
    bm = editmode(o)
    bpy.ops.mesh.select_mode(type='VERT')
    for v in bm.verts:
        v.select_set(False)
    for v in bm.verts:
        if pred(v):
            v.select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data)
    return bm


def top(f):
    return f.normal.z > 0.9


def ecenter(e):
    return (e.verts[0].co + e.verts[1].co) / 2


def cube(size=2.0, loc=(0, 0, 0), scale=(1, 1, 1), col=BLUE, name=None):
    objmode()
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc, scale=scale)
    o = C.active_object
    if scale != (1, 1, 1):
        bpy.ops.object.transform_apply(scale=True)
    if name:
        o.name = name
    return paint(o, col)


def cyl(r=0.5, depth=1.0, loc=(0, 0, 0), verts=32, col=BLUE, rot=(0, 0, 0)):
    objmode()
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=depth, location=loc, vertices=verts, rotation=rot)
    return paint(C.active_object, col)


def sphere(r=0.5, loc=(0, 0, 0), col=BLUE, seg=32, rings=16):
    objmode()
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=loc, segments=seg, ring_count=rings)
    return paint(C.active_object, col)


def grid(x=8, y=8, size=2.0, loc=(0, 0, 0), col=BLUE):
    objmode()
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=x, y_subdivisions=y, size=size, location=loc)
    return paint(C.active_object, col)


def poly_curve(pts, closed=False, name="Path", bevel=0.0, col=ORANGE, kind='POLY'):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    sp = cu.splines.new(kind)
    if kind == 'BEZIER':
        sp.bezier_points.add(len(pts) - 1)
        for p, c in zip(sp.bezier_points, pts):
            p.co = c
            p.handle_left_type = p.handle_right_type = 'AUTO'
    else:
        sp.points.add(len(pts) - 1)
        for p, c in zip(sp.points, pts):
            p.co = (*c, 1)
    sp.use_cyclic_u = closed
    cu.bevel_depth = bevel
    cu.bevel_resolution = 3
    o = bpy.data.objects.new(name, cu)
    C.collection.objects.link(o)
    return paint(o, col)


def show_curve(o, r=0.03, col=ORANGE):
    """A spline has no surface to render: give it a thin round section (display only)."""
    if o is not None and o.type == 'CURVE' and o.data.bevel_depth == 0 and o.data.extrude == 0 \
            and o.data.bevel_object is None and not any(m.type == 'NODES' for m in o.modifiers):
        o.data.bevel_depth = r
        o.data.bevel_resolution = 3
        o.data.fill_mode = 'FULL'
        paint(o, col)
    return o


def marker(loc, col=ORANGE, r=0.08, name="marker"):
    """A small dot (the origin, a picked point)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=r)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    C.collection.objects.link(o)
    o.location = loc
    o["mp_overlay"] = 1
    for p in me.polygons:
        p.use_smooth = True
    return paint(o, col)


def cursor_mark(loc, r=0.22):
    """The 3D cursor: a red ring with a dark dot."""
    me = bpy.data.meshes.new("cursor")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=False, segments=24, radius1=r, radius2=r, depth=0.04)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("cursor", me)
    C.collection.objects.link(o)
    o.location = loc
    o["mp_overlay"] = 1
    o["mp_noframe"] = 1
    so = o.modifiers.new("t", 'SOLIDIFY')
    so.thickness = 0.04
    return paint(o, RED)


def overlays_clear():
    for o in list(bpy.data.objects):
        if o.get("mp_overlay"):
            bpy.data.objects.remove(o)


def edge_lines(o, pred, col, r=0.025, name="edges"):
    """Thin tubes along the edges of o where pred(edge, mesh) is true (marks, selections: Workbench can't draw them)."""
    objmode()
    me = o.data
    segs = []
    for e in me.edges:
        if pred(e, me):
            segs.append((o.matrix_world @ me.vertices[e.vertices[0]].co, o.matrix_world @ me.vertices[e.vertices[1]].co))
    return tubes(segs, col, r, name)


def tubes(segs, col, r=0.025, name="edges"):
    """A mesh of thin 6-sided tubes along the segments [(a, b)] (world space), an overlay."""
    if not segs:
        return None
    bm = bmesh.new()
    for a, b in segs:
        d = b - a
        if d.length < 1e-6:
            continue
        rot = d.to_track_quat('Z', 'Y').to_matrix().to_4x4()
        m = Matrix.Translation((a + b) / 2) @ rot
        bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=r, radius2=r, depth=d.length + r, matrix=m)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    C.collection.objects.link(ob)
    ob["mp_overlay"] = 1
    ob["mp_noframe"] = 1
    return paint(ob, col)


def wire(o, col=DARK, r=0.008):
    """The part's edges as thin dark lines (topology tools: you see the faces change). A copy of its mesh with a
    Wireframe modifier: fast on a dense cage."""
    objmode()
    me = o.data.copy()
    ob = bpy.data.objects.new("wire", me)
    C.collection.objects.link(ob)
    ob.matrix_world = o.matrix_world
    ob["mp_overlay"] = 1
    ob["mp_noframe"] = 1
    m = ob.modifiers.new("w", 'WIREFRAME')
    m.thickness = 2 * r / max(min(o.matrix_world.to_scale()), 1e-6)
    m.use_replace = True
    m.use_even_offset = False
    m.offset = 0.0
    m.use_relative_offset = False
    me.materials.clear()
    me.materials.append(mat("c%.2f_%.2f_%.2f" % col, col))
    for p_ in me.polygons:
        p_.material_index = 0
    return ob


def attr_true(name, kind='BOOLEAN'):
    def pred(e, me):
        a = me.attributes.get(name)
        if a is None or a.domain != 'EDGE':
            return False
        v = a.data[e.index].value
        return bool(v) if kind == 'BOOLEAN' else v > 1e-4
    return pred


def sharp(e, me):
    return attr_true("sharp_edge")(e, me)


def seam(e, me):
    return e.use_seam


def crease(e, me):
    return attr_true("crease_edge", 'FLOAT')(e, me)


def bweight(e, me):
    return attr_true("bevel_weight_edge", 'FLOAT')(e, me)


def selected_edge(e, me):
    return e.select


def show_marks(o):
    """Draw the marks of o: sharp cyan, seam red, crease magenta, bevel weight yellow."""
    overlays_clear()
    for pred, col in ((sharp, CYAN), (seam, RED), (crease, MAGENTA), (bweight, YELLOW)):
        edge_lines(o, pred, col, r=0.045)


def hilite_selected(o, col=ORANGE):
    """Selected faces of o get the orange slot (they keep it through the tool: you see what it acted on)."""
    objmode()
    paint(o, col, slot=1)
    for p in o.data.polygons:
        p.material_index = 1 if p.select else 0


def renderables():
    out = []
    for o in C.scene.objects:
        if o.type in {'MESH', 'CURVE', 'FONT', 'SURFACE'} and not o.hide_render and o.visible_get() \
                and o.display_type not in {'WIRE', 'BOUNDS'} and not o.get("mp_noframe"):
            out.append(o)
    return out


def bbox(objs):
    """World bounds of what the objects show (from their evaluated meshes: a curve's bound_box is not reliable)."""
    dg = C.evaluated_depsgraph_get()
    pts = []
    for o in objs:
        e = o.evaluated_get(dg)
        try:
            me = e.to_mesh()
        except (RuntimeError, ReferenceError):
            me = None
        if me is not None and len(me.vertices):
            mw = e.matrix_world
            pts += [mw @ v.co for v in me.vertices]
        try:
            e.to_mesh_clear()
        except RuntimeError:
            pass
    if not pts:
        return Vector((-1, -1, -1)), Vector((1, 1, 1))
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def make_camera(lo, hi, direction, margin):
    cam = bpy.data.objects.get("mp_cam")
    if cam is None:
        cam = bpy.data.objects.new("mp_cam", bpy.data.cameras.new("mp_cam"))
        C.scene.collection.objects.link(cam)
    cam.data.type = 'ORTHO'
    ctr = (lo + hi) / 2
    span = max((hi - lo).length, 1e-3)
    d = Vector(direction).normalized()
    # fit the box seen from this direction into the 1.6 : 1 frame
    rot = (-d).to_track_quat('-Z', 'Y')
    inv = rot.to_matrix().inverted()
    corners = [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    loc = [inv @ (c - ctr) for c in corners]
    wx = max(p.x for p in loc) - min(p.x for p in loc)
    wy = max(p.y for p in loc) - min(p.y for p in loc)
    cam.data.ortho_scale = max(wx, wy * W / H, span * 0.25) * margin
    cam.data.clip_start = 0.01
    cam.data.clip_end = span * 40
    C.scene.camera = cam
    return cam, ctr, span


def place_camera(cam, ctr, span, direction, ang):
    d = Matrix.Rotation(ang, 3, 'Z') @ Vector(direction).normalized()
    cam.location = ctr + d * span * 6
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()


def sync_render():
    """Workbench renders with the render switches: give them the viewport's (hidden cutters, Smooth Preview off)."""
    for o in C.scene.objects:
        if o.get("mp_show"):
            o.hide_render = False
            continue
        if o.hide_get() or o.display_type in {'WIRE', 'BOUNDS'}:
            o.hide_render = True
        for m in getattr(o, "modifiers", []):
            m.show_render = m.show_viewport
            if m.type == 'SUBSURF':                  # render as the viewport shows it (a cage: level 6 is slow)
                m.render_levels = min(m.levels, 3)


def ease(t):
    return 0.5 - 0.5 * math.cos(math.pi * max(0.0, min(1.0, t)))


def wire_eval(o, col=DARK, r=0.006):
    """Like wire(), but of what o shows (its modifiers applied): the edges a modifier adds (a bevel's rows) show."""
    objmode()
    C.view_layer.update()
    dg = C.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), depsgraph=dg)
    ob = bpy.data.objects.new("wire", me)
    C.collection.objects.link(ob)
    ob.matrix_world = o.matrix_world
    ob["mp_overlay"] = 1
    ob["mp_noframe"] = 1
    m = ob.modifiers.new("w", 'WIREFRAME')
    m.thickness = 2 * r / max(min(o.matrix_world.to_scale()), 1e-6)
    m.use_replace = True
    m.use_even_offset = False
    m.offset = 0.0
    m.use_relative_offset = False
    me.materials.clear()
    me.materials.append(mat("c%.2f_%.2f_%.2f" % col, col))
    for p_ in me.polygons:
        p_.material_index = 0
    return ob


def quantize(strip, colors=64):
    """64-colour PNG. A plain median cut gives the palette to the big areas (background, the blue part), and a thin
    orange line (a selected edge, a logo outline) came out grey: the coloured pixels get extra weight first."""
    from PIL import Image
    import numpy as np
    a = np.asarray(strip).reshape(-1, 3).astype(np.int16)
    sat = a.max(1) - a.min(1)
    blue = (a[:, 2] > a[:, 0] + 25)                    # the part's own blues have enough palette already
    hot = a[(sat > 60) & ~blue]
    src = strip
    if len(hot):
        reps = max(1, int(0.15 * len(a) / len(hot)))
        extra = np.tile(hot, (reps, 1))[: int(0.25 * len(a))].astype(np.uint8)
        rows = max(1, -(-len(extra) // strip.width))
        pad = np.zeros((rows * strip.width, 3), np.uint8)
        pad[: len(extra)] = extra
        pad[len(extra):] = np.asarray(strip)[0, 0]
        src = Image.new("RGB", (strip.width, strip.height + rows))
        src.paste(strip, (0, 0))
        src.paste(Image.fromarray(pad.reshape(rows, strip.width, 3)), (0, strip.height))
    pal = src.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    return strip.quantize(palette=pal, dither=Image.Dither.NONE)


def render_frames(name, build, change=None, anim=None, direction=(1.0, -1.25, 0.85), margin=1.25, orbit=24,
                  hold=HOLD, frame=None, post=None, steps=None, box=None):
    """build() -> ctx (anything). change(ctx): the tool, at frame `hold`. anim(ctx, t): a setting sweeping 0 → 1.
    post(ctx): after change (hide cutters, draw marks). frame(ctx) -> the objects to frame (default: all visible).
    box: ((x, y, z), (x, y, z)) world bounds to frame instead (a close-up on a small detail: the rest of the part
    runs out of the picture)."""
    from PIL import Image
    reset()
    ctx = build()
    objmode()
    C.view_layer.update()
    objs = frame(ctx) if frame else renderables()
    lo, hi = bbox(objs)
    if box is not None:
        lo, hi = Vector(box[0]), Vector(box[1])
    if (change is not None or anim is not None) and box is None:          # frame the "after" too
        try:
            if change is not None:
                change(ctx)
                objmode()
                if post:
                    post(ctx)
            if anim is not None:
                anim(ctx, 1.0)
            C.view_layer.update()
            l2, h2 = bbox(frame(ctx) if frame else renderables())
            lo = Vector(map(min, lo, l2))
            hi = Vector(map(max, hi, h2))
        finally:
            reset()
            ctx = build()
            objmode()
    cam, ctr, span = make_camera(lo, hi, direction, margin)
    frames = []
    for i in range(FRAMES):
        t = i / (FRAMES - 1)
        place_camera(cam, ctr, span, direction, math.radians(orbit) * (t - 0.5))
        if change is not None and i == hold:
            change(ctx)
            objmode()
            if post:
                post(ctx)
        for k, fn in (steps or ()):          # several clicks (a cycle)
            if i == k:
                fn(ctx)
                objmode()
        if anim is not None:
            anim(ctx, ease((t - 0.08) / 0.84))
        objmode()
        sync_render()
        C.view_layer.update()
        path = f"{TMP}/{name}_{i:02d}.png"
        C.scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        frames.append(Image.open(path).convert("RGB"))
    strip = Image.new("RGB", (W * FRAMES, H))
    for i, f in enumerate(frames):
        strip.paste(f, (i * W, 0))
    q = quantize(strip)
    q.save(os.path.join(OUT, name + ".png"), optimize=True)
    print("explainer", name, flush=True)


# ---------------------------------------------------------------------------- the catalogue

CLIPS = {}          # key -> (function making it, idname, props)


def clip(idname, props=None, **kw):
    """Register a clip for the tile (idname, props): kw go to render_frames."""
    k = EX.key(idname, props)

    def deco(build):
        CLIPS[k] = (lambda: render_frames(k, build, **kw), idname, props)
        return build
    return deco


def add(idname, props, build, **kw):
    k = EX.key(idname, props)
    CLIPS[k] = (lambda: render_frames(k, build, **kw), idname, props)


def op(idname, **props):
    mod, fn = idname.split(".")
    return getattr(getattr(bpy.ops, mod), fn)('EXEC_DEFAULT', **props)


# ============================================================================ Create

def _turn(ctx, t):
    for o in ctx:
        o.rotation_euler.z = o.get("rz0", 0.0) + t * math.pi * 0.6 - 0.3


for _k in ('CUBE', 'CYLINDER', 'SPHERE', 'PLANE', 'TORUS'):
    def _b(k=_k):
        op("modpro.add", kind=k)
        return [paint(C.active_object, BLUE)]
    add("modpro.add", {"kind": _k}, _b, anim=_turn, orbit=0, margin=1.2)


def _plate(size=2.4, col=GREY):
    p = cube(1, scale=(size, size * 0.8, 0.1), loc=(0, 0, -0.05), col=col, name="Plate")
    return p


def _part(props, plate=True, col=STEEL):
    def b():
        objs = []
        if plate:
            p = _plate(0.6)
            objs.append(p)
            select(p)
        op("modpro.lib_part", **props)
        o = C.active_object
        paint(o, col)
        o.parent = None
        return [o]
    return b


for _key, _props in (("bolt_hex", {"key": "bolt_hex", "head": 'PANEL', "shaft": 'PANEL'}), ("nut", {"key": "nut"}),
                     ("rivet", {"key": "rivet"}), ("vent", {"key": "vent"}), ("slot", {"key": "slot"}),
                     ("spring", {"key": "spring"})):
    add("modpro.lib_part", _props, _part(_props, plate=False, col=BLUE), anim=_turn, orbit=0, margin=1.25)
# the Bolt's options (Create › Parts, right-click Bolt): what each one makes
for _props in ({"key": "bolt_hex", "head": 'HEX', "shaft": 'OFF'}, {"key": "bolt_hex", "head": 'ROUND', "shaft": 'OFF'},
               {"key": "bolt_hex", "head": 'HEX', "shaft": 'ON'}):
    add("modpro.lib_part", _props, _part(_props, plate=False, col=BLUE), anim=_turn, orbit=0, margin=1.25,
        direction=(1.0, -1.25, 0.55))


def _shape(kind, output='MESH', action='SOLID', extra=None, pts=(), w=1.6, h=1.0, r=0.8):
    from modpro import shape as SH

    def b():
        plate = _plate(3.0)
        fr = Matrix.Translation((0, 0, 0.0))
        o = SH.make_shape(C, fr, kind, pts2d=pts, width=w, height=h, radius=r, action=action,
                          target=plate if action == 'CUT' else None, output=output, extra=extra or {})
        if o.type == 'MESH':
            paint(o, BLUE)
        elif o.type == 'FONT':
            paint(o, BLUE)
        else:
            show_curve(o, 0.05)
        return {"o": o, "plate": plate, "d": o.modpro_shape.depth}

    def anim(ctx, t):
        o = ctx["o"]
        if o.type == 'MESH' or o.type == 'FONT':
            sh = o.modpro_shape
            if action == 'CUT':
                sh.depth = max(0.02, 0.3 * t)
            else:
                sh.depth = max(0.01, (0.2 if kind == 'TEXT' else 0.6) * t)
        else:
            o.data.bevel_factor_end = max(0.02, t)
    return b, anim


_STAR = {"sides": 5, "inner": 0.45}
_POLY = [(-0.9, -0.5), (0.7, -0.6), (0.9, 0.3), (0.0, 0.7), (-0.8, 0.4)]
_FREE = [(math.cos(a) * (0.8 + 0.18 * math.sin(3 * a)), math.sin(a) * (0.55 + 0.12 * math.cos(5 * a)))
         for a in [i * math.tau / 40 for i in range(40)]]
_LINE = [(-1.0, -0.5), (-0.2, 0.4), (0.5, -0.3), (1.0, 0.5)]
for _mode, _out, _kw in (('POLY', 'MESH', dict(pts=_POLY)), ('RECT', 'MESH', {}), ('CIRCLE', 'MESH', {}),
                         ('NGON', 'MESH', dict(extra={"sides": 6})), ('ELLIPSE', 'MESH', dict(extra={"sides": 48})),
                         ('STAR', 'MESH', dict(extra=_STAR)), ('FREEHAND', 'MESH', dict(pts=_FREE)),
                         ('TEXT', 'MESH', {}), ('DONUT', 'MESH', dict(extra={"sides": 48, "inner": 0.5})),
                         ('EGG', 'MESH', dict(extra={"sides": 48, "inner": 0.5})),
                         ('LINE', 'CURVE', dict(pts=_LINE)), ('ARC', 'CURVE', dict(extra={"sides": 32})),
                         ('HELIX', 'CURVE', {}), ('RECT', 'CURVE', {}), ('CIRCLE', 'CURVE', {}),
                         ('ELLIPSE', 'CURVE', dict(extra={"sides": 48})), ('STAR', 'CURVE', dict(extra=_STAR)),
                         ('FREEHAND', 'CURVE', dict(pts=_FREE))):
    _b, _a = _shape(_mode, _out, **_kw)
    add("modpro.draw_shape", {"mode": _mode, "action": 'SOLID', "output": _out}, _b, anim=_a, margin=1.15,
        direction=(0.25, -1.2, 1.3) if _mode == 'TEXT' else (0.6, -1.3, 1.1), orbit=10 if _mode == 'TEXT' else 24)
_b, _a = _shape('POLY', 'MESH', action='CUT', pts=_POLY)
add("modpro.draw_shape", {"mode": 'POLY', "action": 'CUT', "output": 'MESH'}, _b, anim=_a, margin=1.15,
    direction=(0.6, -1.3, 1.1))


def _sdf_scene():
    a = cube(1.4, col=BLUE)
    s = sphere(0.6, loc=(1.15, 0, 0.3), col=BLUE)
    select(a, s, active=a)
    return a, s


def _sdf_show(h):
    """Render a plain copy of the SDF result (its parts draw as wires in Workbench)."""
    dg = C.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(h.evaluated_get(dg))
    sh = bpy.data.objects.get("sdf_shown")
    if sh is None:
        sh = bpy.data.objects.new("sdf_shown", me)
        C.collection.objects.link(sh)
    else:
        old = sh.data
        sh.data = me
        bpy.data.meshes.remove(old)
    sh.matrix_world = h.matrix_world
    paint(sh, BLUE)
    h.hide_render = True
    for o in C.scene.objects:
        if o.get("modpro_sdf_part") or (o is not sh and o.name != "mp_cam" and o is not h and o.type == 'MESH'):
            o.hide_render = True
    return sh


@clip("modpro.sdf_blend", direction=(0.9, -1.4, 0.8), margin=1.3)
def _sdf_blend():
    a, s = _sdf_scene()
    return {"a": a, "s": s}


def _sdf_change(ctx):
    from modpro import sdf as SD
    op("modpro.sdf_blend")
    h = C.active_object
    SD.set_input(SD.sdf_mod(h), "Blend", 0.45)
    ctx["h"] = h
    _sdf_show(h)


CLIPS[EX.key("modpro.sdf_blend")] = (lambda: render_frames(EX.key("modpro.sdf_blend"), _sdf_blend, change=_sdf_change,
                                                          direction=(0.9, -1.4, 0.8), margin=1.3),
                                     "modpro.sdf_blend", None)


def _sdf_carve_build():
    from modpro import sdf as SD
    a, s = _sdf_scene()
    s.location = (0.55, -0.2, 0.45)
    op("modpro.sdf_blend")
    h = C.active_object
    SD.set_input(SD.sdf_mod(h), "Blend", 0.12)
    _sdf_show(h)
    return {"h": h, "a": a, "s": s}


def _sdf_carve(ctx):
    s = ctx["s"]
    select(s)
    op("modpro.sdf_part", action='SUBTRACT')
    _sdf_show(ctx["h"])


add("modpro.sdf_part", {"action": 'SUBTRACT'}, _sdf_carve_build, change=_sdf_carve, direction=(0.9, -1.4, 0.8),
    margin=1.3)



# ============================================================================ Edit

def subcube(cuts=0, size=2.0, col=BLUE):
    o = cube(size, col=col)
    if cuts:
        bm = editmode(o)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
        bmesh.update_edit_mesh(o.data)
        objmode()
    return o


def ed(idname, props, shape, selector, how='faces', call=None, wire_on=False, **kw):
    """An Edit Mode tool: shape() -> part, selector(part) selects in Edit Mode; the selection shows orange (faces)
    or as orange lines (edges / points), then the tool runs on it."""
    def build():
        o = shape()
        selector(o)
        objmode()
        if how == 'faces':
            hilite_selected(o)
        elif how == 'edges':
            edge_lines(o, selected_edge, ORANGE, r=0.03)
        elif how == 'verts':
            for v in o.data.vertices:
                if v.select:
                    marker(o.matrix_world @ v.co, ORANGE, 0.07)
        if wire_on:
            wire(o)
        return {"o": o}

    def change(ctx):
        o = ctx["o"]
        editmode(o)
        if call:
            call(o)
        else:
            op(idname, **(props or {}))
        objmode()
        overlays_clear()
        if wire_on:
            wire(o)

    add(idname, props, build, change=change, **kw)


def faces_where(pred):
    return lambda o: sel_faces(o, pred)


def edges_where(pred):
    return lambda o: sel_edges(o, pred)


def verts_where(pred):
    return lambda o: sel_verts(o, pred)


def tweak_step(kind, setup, field, v0, v1, idname, props=None, extra=None, shape=None, **kw):
    """A History step whose value sweeps (the old explainers: Extrude, Inset, Bevel)."""
    from modpro import tweak

    def build():
        o = shape() if shape else cube(2)
        setup(o)
        objmode()
        hilite_selected(o)
        editmode(o)
        tweak.start(C, kind, **{field: v0})
        objmode()
        return {"o": o}

    def anim(ctx, t):
        st = ctx["o"].modpro_hist.steps[-1]
        setattr(st, field, v0 + (v1 - v0) * t)
        for f, (a, b) in (extra or {}).items():
            setattr(st, f, a + (b - a) * t)
    add(idname, props, build, anim=anim, **kw)


tweak_step('EXTRUDE', faces_where(top), "amount", 0.0, 1.2, "modpro.extrude", margin=1.35)
tweak_step('INSET', faces_where(top), "thickness", 0.0, 0.5, "modpro.inset", extra={"depth": (0.0, -0.5)}, margin=1.35)
tweak_step('BEVEL', edges_where(lambda e: True), "width", 0.0, 0.35, "modpro.bevel", margin=1.35)

ed("modpro.smart_inset", None, lambda: subcube(1), faces_where(top), margin=1.35,
   call=lambda o: op("modpro.smart_inset", thickness=0.25, depth=-0.3) if "thickness" in
   bpy.ops.modpro.smart_inset.get_rna_type().properties else op("modpro.smart_inset"))
ed("modpro.step", {"op": 'GRID_FILL'}, lambda: _open_top(cuts=2), edges_where(lambda e: e.is_boundary), how='edges',
   wire_on=True, margin=1.35, direction=(0.8, -1.2, 1.3))
ed("modpro.step", {"op": 'FILL'}, lambda: _open_top(cuts=0, circle=True), edges_where(lambda e: e.is_boundary),
   how='edges', wire_on=True, margin=1.35, direction=(0.8, -1.2, 1.3))
ed("modpro.step", {"op": 'SUBDIVIDE'}, lambda: cube(2), faces_where(top), wire_on=True, margin=1.35)
ed("modpro.step", {"op": 'SMOOTH_SUB'}, lambda: cube(2), faces_where(lambda f: True), wire_on=True, margin=1.35)
ed("modpro.step", {"op": 'MERGE'}, lambda: cube(2), verts_where(lambda v: v.co.z > 0 and v.co.x > 0), how='verts',
   margin=1.35)
ed("modpro.step", {"op": 'DISSOLVE'}, lambda: subcube(2), faces_where(lambda f: True), wire_on=True, margin=1.35,
   post=None)
ed("modpro.step", {"op": 'QUADS'}, lambda: _triangulated(), faces_where(lambda f: True), wire_on=True, margin=1.35)
ed("modpro.circularize", None, lambda: subcube(4), faces_where(lambda f: top(f) and abs(f.calc_center_median().x) < 0.65
                                                               and abs(f.calc_center_median().y) < 0.65), wire_on=True, margin=1.35,
   direction=(0.6, -1.0, 1.4))
ed("modpro.circle", None, lambda: subcube(4), faces_where(lambda f: top(f) and abs(f.calc_center_median().x) < 0.65
                                                          and abs(f.calc_center_median().y) < 0.65), wire_on=True, margin=1.35,
   direction=(0.6, -1.0, 1.4))
ed("modpro.hole", None, lambda: subcube(4), faces_where(lambda f: top(f) and abs(f.calc_center_median().x) < 0.65
                                                        and abs(f.calc_center_median().y) < 0.65), wire_on=True, margin=1.35,
   direction=(0.6, -1.0, 1.4))
ed("modpro.flatten", None, lambda: _bumpy(), faces_where(top), wire_on=True, margin=1.35, direction=(1.2, -1.0, 0.5))
ed("modpro.straighten", None, lambda: _wavy_strip(), edges_where(lambda e: e.is_boundary and ecenter(e).y < -0.2
                                                                 and abs(e.verts[0].co.y - e.verts[1].co.y) < 0.3), how='edges',
   wire_on=True, margin=1.2, direction=(0.3, -1.0, 1.6))
ed("modpro.relax", None, lambda: _noisy_grid(), faces_where(lambda f: True), wire_on=True, margin=1.2, direction=(0.4, -1.0, 1.5))
ed("modpro.spin", None, lambda: _profile_mesh(), edges_where(lambda e: True), how='edges', margin=1.6)
ed("modpro.panel_line", None, lambda: subcube(1), edges_where(lambda e: abs(ecenter(e).z - 1) < 1e-3 and
                                                              abs(ecenter(e).x) < 1e-3), how='edges', margin=1.35)
for _ax in "XYZ":
    for _pos in (True, False):
        ed("modpro.symmetrize", {"axis": _ax, "positive": _pos}, lambda ax=_ax, pos=_pos: _lopsided(ax, pos),
           faces_where(lambda f: True), how=None, margin=1.3)
ed("modpro.surface_edges", None, lambda: _two_chains(), edges_where(lambda e: True), how='edges', margin=1.3,
   direction=(0.6, -1.2, 1.0))
ed("modpro.bevel_weight", None, lambda: cube(2), edges_where(lambda e: abs(ecenter(e).z - 1) < 1e-3), how='edges',
   margin=1.35, post=lambda ctx: _weighted_bevel(ctx["o"]))


def _weighted_bevel(o):
    show_marks(o)
    m = o.modifiers.new("Bevel", 'BEVEL')
    m.limit_method = 'WEIGHT'
    m.width = 0.3
    m.segments = 4


def _open_top(cuts=2, circle=False):
    if circle:
        o = cyl(1.0, 1.4, verts=16)
    else:
        o = subcube(cuts)
    bm = editmode(o)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.normal.z > 0.9], context='FACES')
    bmesh.update_edit_mesh(o.data)
    objmode()
    return o


def _triangulated():
    o = subcube(1)
    bm = editmode(o)
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bmesh.update_edit_mesh(o.data)
    objmode()
    return o


def _bumpy():
    o = subcube(3)
    import random
    rnd = random.Random(3)
    for v in o.data.vertices:
        if v.co.z > 0.99:
            v.co.z += rnd.uniform(-0.5, 0.5)
    return o


def _wavy_strip():
    o = grid(8, 2, 2.0)
    o.scale.y = 0.5
    bpy.ops.object.transform_apply(scale=True)
    for v in o.data.vertices:
        v.co.y += 0.25 * math.sin(v.co.x * 4) if v.co.y < 0 else 0
        v.co.z += 0.15 * math.cos(v.co.x * 3)
    for v in o.data.vertices:
        if v.co.y < -0.2:
            v.co.y = -0.5 + 0.25 * math.sin(v.co.x * 4)
    return o


def _noisy_grid():
    import random
    o = grid(10, 10, 2.0)
    rnd = random.Random(1)
    for v in o.data.vertices:
        if abs(v.co.x) < 0.99 and abs(v.co.y) < 0.99:
            v.co.x += rnd.uniform(-0.07, 0.07)
            v.co.y += rnd.uniform(-0.07, 0.07)
            v.co.z += rnd.uniform(-0.05, 0.05)
    return o


def _doubled():
    o = subcube(1)
    bm = editmode(o)
    geom = bmesh.ops.duplicate(bm, geom=[f for f in bm.faces if f.normal.x > 0.9])["geom"]
    for v in [g for g in geom if isinstance(g, bmesh.types.BMVert)]:
        v.co.x += 0.0
    bmesh.ops.reverse_faces(bm, faces=[f for f in bm.faces if f.normal.y < -0.9])
    bmesh.update_edit_mesh(o.data)
    objmode()
    return o


def _profile_mesh():
    me = bpy.data.meshes.new("prof")
    o = bpy.data.objects.new("Vase", me)
    C.collection.objects.link(o)
    bm = bmesh.new()
    vs = [bm.verts.new((r, 0, z)) for r, z in ((0, 0), (0.8, 0), (0.9, 0.3), (0.5, 1.0), (0.6, 1.6), (0, 1.6))]
    for a, b in zip(vs, vs[1:]):
        bm.edges.new((a, b))
    bm.to_mesh(me)
    bm.free()
    paint(o, BLUE)
    return o


def _lopsided(ax, pos):
    o = subcube(1)
    i = "XYZ".index(ax)
    s = 1 if pos else -1
    for v in o.data.vertices:          # the side that is copied: a bump; the other side: flat
        if v.co[i] * s > 0.5:
            v.co[i] += 0.5 * s
            j = (i + 1) % 3
            v.co[j] *= 0.6
    return o


def _two_chains():
    me = bpy.data.meshes.new("chains")
    bm = bmesh.new()
    for y, amp in ((-0.7, 0.2), (0.7, -0.15)):
        vs = [bm.verts.new((x * 0.4 - 1.2, y, amp * math.sin(x))) for x in range(7)]
        for a, b in zip(vs, vs[1:]):
            bm.edges.new((a, b))
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("Chains", me)
    C.collection.objects.link(o)
    return paint(o, BLUE)


# marks (Edges family): Workbench can't draw them, so they show as coloured lines on the part
def _mark_build(kind, clear):
    def b():
        o = subcube(1)
        if clear:                                   # Clear: the part has the marks first
            sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3 or abs(ecenter(e).x - 1) < 1e-3)
            op("modpro.mark_edges", kind=kind)
            objmode()
        sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3 and (abs(abs(ecenter(e).x) - 1) < 1e-3 or
                                                                 abs(abs(ecenter(e).y) - 1) < 1e-3))
        objmode()
        show_marks(o)
        edge_lines(o, selected_edge, ORANGE, r=0.018)
        return {"o": o}

    def change(ctx):
        o = ctx["o"]
        editmode(o)
        op("modpro.mark_edges", kind=kind, **({"clear": True} if clear else {}))
        objmode()
    return b, change


def _post_marks(ctx):
    o = ctx["o"]
    show_marks(o)
    if any(crease(e, o.data) for e in o.data.edges):
        pass


for _kind in ('SHARP', 'CREASE', 'SEAM'):
    for _clear in (False, True):
        _b, _c = _mark_build(_kind, _clear)
        add("modpro.mark_edges", {"kind": _kind, **({"clear": True} if _clear else {})}, _b, change=_c,
            post=_post_marks, margin=1.35)


def _bw_clear():
    o = subcube(0)
    sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3)
    op("modpro.bevel_weight")
    objmode()
    _weighted_bevel(o)
    sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3 and ecenter(e).x > 0.5)
    objmode()
    return {"o": o}


add("modpro.bevel_weight", {"clear": True}, _bw_clear,
    change=lambda ctx: (editmode(ctx["o"]), op("modpro.bevel_weight", clear=True)), post=lambda ctx: show_marks(ctx["o"]),
    margin=1.35)


def _hover_build():
    o = subcube(1)
    show_marks(o)
    return {"o": o}


def _hover_mark(ctx):
    """Hover Mark marks the edge under the mouse on click: here two loops, a seam and a sharp ring."""
    o = ctx["o"]
    sel_edges(o, lambda e: abs(ecenter(e).x) < 1e-3 and abs(abs(ecenter(e).y) - 1) < 1e-3 or
              abs(ecenter(e).x) < 1e-3 and abs(abs(ecenter(e).z) - 1) < 1e-3)
    op("modpro.mark_edges", kind='SEAM')
    sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3 and (abs(abs(ecenter(e).x) - 1) < 1e-3 or
                                                             abs(abs(ecenter(e).y) - 1) < 1e-3))
    op("modpro.mark_edges", kind='SHARP')
    objmode()
    show_marks(o)


add("modpro.modal_seam", None, _hover_build, change=_hover_mark, margin=1.35)


def _sharp_angle():
    o = _chamfered_block()
    show_marks(o)
    return {"o": o}


def _chamfered_block():
    o = cube(2)
    bm = editmode(o)
    bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs(ecenter(e).z - 1) < 1e-3 and ecenter(e).x > 0.5],
                    offset=0.5, segments=1, affect='EDGES', profile=0.5)
    bmesh.update_edit_mesh(o.data)
    objmode()
    return o


add("modpro.select_sharp", None, _sharp_angle,
    change=lambda ctx: (editmode(ctx["o"]), op("modpro.select_sharp")), post=lambda ctx: show_marks(ctx["o"]),
    margin=1.35)


def _copy_into_build(move):
    def b():
        a = subcube(0)
        bm = editmode(a)
        bmesh.ops.create_cube(bm, size=0.8, matrix=Matrix.Translation((0, 0, 1.6)))
        bmesh.update_edit_mesh(a.data)
        objmode()
        tgt = cyl(0.8, 0.5, loc=(2.6, 0, 0), col=GREY)
        select(tgt, a, active=a)
        sel_faces(a, lambda f: f.calc_center_median().z > 1.15)
        objmode()
        hilite_selected(a)
        return {"a": a, "t": tgt}

    def change(ctx):
        a, t = ctx["a"], ctx["t"]
        select(t, a, active=a)
        bpy.ops.object.mode_set(mode='EDIT')
        r = op("modpro.copy_into", move=move, **({"target": t.name} if "target" in
                                                   bpy.ops.modpro.copy_into.get_rna_type().properties else {}))
        objmode()
        paint(t, GREY)
        paint(t, ORANGE, slot=1)
    return b, change


for _mv in (False, True):
    _b, _c = _copy_into_build(_mv)
    add("modpro.copy_into", {"move": _mv}, _b, change=_c, margin=1.2, direction=(0.8, -1.4, 0.8))



# ---- Edit tab, Object Mode tiles and the mouse-driven tools (their module functions)

def bm_change(o, fn):
    """Run fn(bm) on o in Edit Mode (the function the tool calls when you click)."""
    bm = editmode(o)
    fn(bm)
    bmesh.update_edit_mesh(o.data)
    objmode()


def _bridge_build():
    me = bpy.data.meshes.new("loops")
    bm = bmesh.new()
    for z, r in ((-0.8, 0.9), (0.8, 0.6)):
        vs = [bm.verts.new((r * math.cos(a), r * math.sin(a), z)) for a in [k * math.tau / 12 for k in range(12)]]
        for a, b in zip(vs, vs[1:] + vs[:1]):
            bm.edges.new((a, b))
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("Loops", me)
    C.collection.objects.link(o)
    paint(o, BLUE)
    edge_lines(o, lambda e, m: True, ORANGE, r=0.035)
    return {"o": o}


def _bridge(ctx):
    o = ctx["o"]
    editmode(o)
    bpy.ops.mesh.select_all(action='SELECT')
    op("modpro.bridge")
    objmode()
    overlays_clear()
    wire(o)


add("modpro.bridge", None, _bridge_build, change=_bridge, margin=1.3, direction=(1.0, -1.25, 0.6))


def _append_build():
    o = grid(2, 2, 2.0)
    wire(o)
    return {"o": o}


def _append(ctx):
    from modpro import bridge as BR
    o = ctx["o"]

    def fn(bm):
        bm.edges.ensure_lookup_table()
        e = max(bm.edges, key=lambda e: ecenter(e).x if e.is_boundary else -9)
        BR.append_polygon(bm, e, [Vector((2.0, 0.6, 0.3)), Vector((2.0, -0.6, 0.3))])
    bm_change(o, fn)
    overlays_clear()
    wire(o)


add("modpro.append_polygon", None, _append_build, change=_append, margin=1.3, direction=(0.8, -1.4, 1.2))


def _weld_build():
    o = grid(2, 2, 2.0)
    for v in o.data.vertices:
        if v.co.x > 0.9 and v.co.y > 0.9:
            v.co.x, v.co.y, v.co.z = 1.4, 1.3, 0.5
    wire(o)
    marker(Vector((1.4, 1.3, 0.5)), ORANGE, 0.08)
    marker(Vector((1.0, 0.0, 0.0)), YELLOW, 0.08)
    return {"o": o}


def _weld(ctx):
    from modpro import weldtools as WT
    o = ctx["o"]

    def fn(bm):
        bm.verts.ensure_lookup_table()
        src = min(bm.verts, key=lambda v: (v.co - Vector((1.4, 1.3, 0.5))).length)
        dst = min(bm.verts, key=lambda v: (v.co - Vector((1.0, 0.0, 0.0))).length)
        WT.weld_verts(bm, src, dst)
    bm_change(o, fn)
    overlays_clear()
    wire(o)


add("modpro.target_weld", None, _weld_build, change=_weld, margin=1.25, direction=(0.6, -1.2, 1.4))


def _dyn_build():
    o = cube(0.8)
    select(o)
    return {"o": o}


def _dyn(ctx):
    select(ctx["o"])
    op("modpro.dynamic_duplicate")
    m = ctx["o"].modifiers[-1]
    if m.type == 'ARRAY':
        m.count = 4
        m.use_relative_offset = True
        m.relative_offset_displace = (1.5, 0, 0)


add("modpro.dynamic_duplicate", None, _dyn_build, change=_dyn, margin=1.2)


def _automirror_build():
    o = _lopsided('X', True)
    select(o)
    return {"o": o}


add("modpro.auto_symmetry", None, _automirror_build,
    change=lambda ctx: (select(ctx["o"]), op("modpro.auto_symmetry")), margin=1.3, direction=(0.2, -1.4, 0.8))


def _loose_build():
    o = cube(1.0, loc=(-0.8, 0, 0))
    bm = editmode(o)
    bmesh.ops.create_cube(bm, size=0.8, matrix=Matrix.Translation((1.6, 0, 0)))
    bmesh.ops.create_cube(bm, size=0.6, matrix=Matrix.Translation((0.8, 1.2, 0)))
    bmesh.update_edit_mesh(o.data)
    objmode()
    return {"o": o}


def _loose(ctx):
    select(ctx["o"])
    op("modpro.split_loose")
    for i, o in enumerate(sorted([x for x in C.scene.objects if x.type == 'MESH'], key=lambda x: x.name)):
        paint(o, (BLUE, ORANGE, GREEN, GREY)[i % 4])


add("modpro.split_loose", None, _loose_build, change=_loose, margin=1.2)


def _live_scene():
    s = sphere(1.0, col=GREY, seg=48, rings=24)
    select(s)
    op("modpro.make_live")
    g = grid(8, 8, 1.4, loc=(0, 0, 1.4))
    paint(g, BLUE)
    wire(g)
    return {"s": s, "o": g}


def _stick(ctx):
    o = ctx["o"]
    editmode(o)
    bpy.ops.mesh.select_all(action='SELECT')
    op("modpro.live_stick_selection")
    objmode()
    overlays_clear()
    wire(o)
    ctx["s"].scale = (0.97, 0.97, 0.97)


add("modpro.live_stick_selection", None, _live_scene, change=_stick, margin=1.2, direction=(1.0, -1.25, 0.5))


def _bendface_build():
    from modpro import tweak
    o = grid(6, 3, 2.0)
    sel_faces(o, lambda f: f.calc_center_median().x > 0.01)
    objmode()
    hilite_selected(o)
    editmode(o)
    tweak.start(C, 'BEND', bend_a=Vector((0, 1, 0)), bend_b=Vector((0, -1, 0)), bend_angle=0.0)
    objmode()
    return {"o": o}


add("modpro.bend_face", None, _bendface_build,
    anim=lambda ctx, t: setattr(ctx["o"].modpro_hist.steps[-1], "bend_angle", math.radians(100) * t),
    direction=(0.3, -1.4, 0.7), margin=1.3)


def _loops_build(n=1):
    o = cube(2)
    wire(o)
    return {"o": o}


def _multicut(ctx):
    from modpro import multicut as MC
    o = ctx["o"]

    def fn(bm):
        bm.edges.ensure_lookup_table()
        e = next(e for e in bm.edges if abs((e.verts[0].co - e.verts[1].co).normalized().z) > 0.9)
        MC.loop_cut(bm, e, 0.5)
    bm_change(o, fn)
    overlays_clear()
    wire(o, ORANGE, 0.012)


def _quickloops(ctx):
    from modpro import multicut as MC
    o = ctx["o"]

    def fn(bm):
        for t in (0.25, 0.5, 0.75):
            bm.edges.ensure_lookup_table()
            e = min((e for e in bm.edges if abs((e.verts[0].co - e.verts[1].co).normalized().z) > 0.9
                     and abs(e.verts[0].co.x - 1) < 1e-3 and abs(e.verts[0].co.y - 1) < 1e-3),
                    key=lambda e: abs(min(e.verts[0].co.z, e.verts[1].co.z) + 1), default=None)
            if e is None:
                break
            lo = min(e.verts, key=lambda v: v.co.z)
            span = abs(e.verts[0].co.z - e.verts[1].co.z)
            want = -1 + 2 * t
            tt = (want - lo.co.z) / span
            if e.verts[0] is not lo:
                tt = 1 - tt
            MC.loop_cut(bm, e, tt)
    bm_change(o, fn)
    overlays_clear()
    wire(o, ORANGE, 0.012)


def _smartslide(ctx):
    from modpro import multicut as MC
    o = ctx["o"]

    def fn(bm):
        bm.edges.ensure_lookup_table()
        e = next(e for e in bm.edges if abs((e.verts[0].co - e.verts[1].co).normalized().z) > 0.9)
        lo = min(e.verts, key=lambda v: v.co.z)
        MC.loop_cut(bm, e, 0.85 if e.verts[0] is lo else 0.15)
    bm_change(o, fn)
    overlays_clear()
    wire(o, ORANGE, 0.012)


add("modpro.multicut", None, _loops_build, change=_multicut, margin=1.35)
add("modpro.quick_loops", None, _loops_build, change=_quickloops, margin=1.35)
add("modpro.smart_slide", None, _loops_build, change=_smartslide, margin=1.35)


def _slidemerge_build():
    o = subcube(1)
    wire(o)
    return {"o": o}


def _slidemerge(ctx):
    from modpro import weldtools as WT
    o = ctx["o"]

    def fn(bm):
        src = min(bm.verts, key=lambda v: (v.co - Vector((0, -1, 1))).length)
        dst = min(bm.verts, key=lambda v: (v.co - Vector((1, -1, 1))).length)
        WT.weld_verts(bm, src, dst)
    bm_change(o, fn)
    overlays_clear()
    wire(o)


add("modpro.slide_merge", None, _slidemerge_build, change=_slidemerge, margin=1.35)


def _resample_build():
    o = cube(2)
    bm = editmode(o)
    bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs(ecenter(e).z - 1) < 1e-3 and ecenter(e).x > 0.5],
                    offset=0.6, segments=3, affect='EDGES', profile=0.5)
    bmesh.update_edit_mesh(o.data)
    objmode()
    wire(o)
    return {"o": o}


def _resample(ctx):
    o = ctx["o"]
    bm = editmode(o)
    for f in bm.faces:
        f.select_set(False)
    for f in bm.faces:
        n = f.normal
        if 0.05 < n.x < 0.99 and n.z > 0.05:
            f.select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data)
    props = {"segments": 8} if "segments" in bpy.ops.modpro.resample.get_rna_type().properties else {}
    op("modpro.resample", **props)
    objmode()
    overlays_clear()
    wire(o)


add("modpro.resample", None, _resample_build, change=_resample, margin=1.35, direction=(1.2, -1.0, 0.6))


# ============================================================================ Curves

for _k in ('C_CIRCLE', 'C_LINE', 'C_RECT', 'C_POLY'):
    def _b(k=_k):
        op("modpro.add", kind=k)
        o = C.active_object
        show_curve(o, 0.05, BLUE)
        return [o]
    add("modpro.add", {"kind": _k}, _b, anim=_turn, orbit=0, margin=1.3, direction=(1.0, -1.25, 1.2))


def _lathe_build():
    o = poly_curve([(0.0, 0, 0), (0.8, 0, 0), (0.9, 0, 0.3), (0.5, 0, 1.0), (0.6, 0, 1.6), (0.0, 0, 1.6)],
                   name="Profile", col=BLUE)
    select(o)
    op("modpro.lathe")
    paint(o, BLUE)
    return {"o": o}


def _lathe_anim(ctx, t):
    from modpro import loft as LF
    LF.lathe_mod(ctx["o"]).angle = 0.8 + (math.tau - 0.8) * t


add("modpro.lathe", None, _lathe_build, anim=_lathe_anim, margin=1.5)


def _loft_build():
    objs = []
    for z, r, n in ((0, 1.0, 4), (1.0, 0.7, 4), (2.0, 0.9, 4)):
        pts = [(r * math.cos(a + 0.785), r * math.sin(a + 0.785), z) for a in [k * math.tau / n for k in range(n)]]
        if z == 1.0:
            pts = [(r * math.cos(a), r * math.sin(a), z) for a in [k * math.tau / 16 for k in range(16)]]
        objs.append(show_curve(poly_curve(pts, closed=True, name=f"P{z}"), 0.04))
    select(*objs)
    return {"objs": objs}


def _loft(ctx):
    for c in ctx["objs"]:
        c.data.bevel_depth = 0
    select(*ctx["objs"])
    op("modpro.loft")
    o = C.active_object
    paint(o, BLUE)
    for c in ctx["objs"]:
        if c is not o:
            c.hide_render = True


add("modpro.loft", None, _loft_build, change=_loft, margin=1.3)


_PATH = [(-1.5, 0, 0), (0, 0, 0), (0, 1.5, 0), (1.2, 1.5, 0.6)]


def _sweep(profile, mode):
    def b():
        if mode == 'CUT':
            plate = cube(1, scale=(3.6, 3.2, 0.6), loc=(0, 0.75, -0.3), col=BLUE)
            path = poly_curve([(-1.5, 0, 0), (0, 0, 0), (0, 1.5, 0), (1.2, 1.5, 0)], name="Path")
            select(plate, path, active=path)
            show_curve(path, 0.03)
            return {"o": path, "plate": plate}
        path = poly_curve(_PATH, name="Path")
        extra = None
        if profile == 'SELECTED':
            pr = poly_curve([(0, 0, 0), (0.3, 0, 0), (0.3, 0.1, 0), (0.1, 0.1, 0), (0.1, 0.3, 0), (0, 0.3, 0)],
                            closed=True, name="MyProfile", col=GREEN)
            pr.location = (-2.2, 0.4, 0.3)
            show_curve(pr, 0.02, GREEN)
            extra = pr
        show_curve(path, 0.03)
        if extra:
            select(extra, path, active=path)
        else:
            select(path)
        return {"o": path, "pr": extra}

    def change(ctx):
        o = ctx["o"]
        if mode == 'CUT':
            select(ctx["plate"], o, active=o)
        elif ctx.get("pr"):
            select(ctx["pr"], o, active=o)
        else:
            select(o)
        o.data.bevel_depth = 0
        r = op("modpro.sweep", profile=profile, mode=mode, **({"size": 0.35} if mode == 'ADD' else {}))
        paint(o, STEEL if mode == 'ADD' else ORANGE)
        if mode == 'CUT':
            o.hide_render = True
        if ctx.get("pr"):
            ctx["pr"]["mp_show"] = 1         # the sweep reads it: it stays in the picture (green)
    add("modpro.sweep", {"profile": profile, "mode": mode}, b, change=change, margin=1.25,
        direction=(1.0, -1.25, 1.0))


for _p in ('ROUND_TUBE', 'I_BEAM', 'L_ANGLE', 'U_CHANNEL', 'RAIL', 'MOLDING', 'SEAL'):
    _sweep(_p, 'ADD')

# your own profile: a "hat" section, about 1 × 1 like the presets (the sweep scales it by Size)
_HAT = [(-0.5, -0.5), (-0.25, -0.5), (-0.25, 0.2), (0.25, 0.2), (0.25, -0.5), (0.5, -0.5), (0.5, -0.3),
        (0.42, -0.3), (0.42, 0.45), (-0.42, 0.45), (-0.42, -0.3), (-0.5, -0.3)]


def _sweep_my_build():
    """The path (orange) and your profile curve. The profile must be a bare curve: the first clip gave it a display
    bevel to make it visible, and a bevelled curve reaches the sweep as a mesh, so the sweep came out empty. Here
    the real profile stays bare (and hidden) and a filled green copy stands next to the path to show it."""
    path = poly_curve(_PATH, name="Path")
    show_curve(path, 0.03)
    pr = poly_curve([(x, y, 0) for x, y in _HAT], closed=True, name="MyProfile", col=GREEN)
    pr.data.dimensions = '2D'
    pr.data.fill_mode = 'NONE'
    pr.hide_render = True
    pr.location = (-2.4, 0.6, 0.4)
    shown = pr.copy()
    shown.data = pr.data.copy()
    C.collection.objects.link(shown)
    shown.data.fill_mode = 'BOTH'
    shown.data.extrude = 0.03
    shown.scale = (0.8, 0.8, 0.8)
    shown.rotation_euler = (math.pi / 2, 0, 0.65)
    shown.hide_render = False
    paint(shown, GREEN)
    select(pr, path, active=path)
    return {"o": path, "pr": pr, "shown": shown}


def _sweep_my(ctx):
    o = ctx["o"]
    select(ctx["pr"], o, active=o)
    o.data.bevel_depth = 0
    op("modpro.sweep", profile='SELECTED', mode='ADD', size=0.35)
    paint(o, STEEL)


add("modpro.sweep", {"profile": 'SELECTED', "mode": 'ADD'}, _sweep_my_build, change=_sweep_my, margin=1.2,
    direction=(1.0, -1.25, 1.0))
for _p in ('V_GROOVE', 'U_GROOVE'):
    _sweep(_p, 'CUT')


def _carray_build():
    link = _chain_link()
    path = poly_curve([(-2, 0, 0), (-0.6, 1.0, 0), (0.8, -0.6, 0), (2.2, 0.4, 0)], name="Path", kind='BEZIER')
    show_curve(path, 0.02)
    select(path, link, active=link)
    return {"o": link, "path": path}


def _chain_link():
    bpy.ops.mesh.primitive_torus_add(major_radius=0.25, minor_radius=0.06, location=(-2.6, -1, 0))
    o = C.active_object
    o.scale.x = 1.6
    bpy.ops.object.transform_apply(scale=True)
    return paint(o, STEEL)


def _carray(ctx):
    select(ctx["path"], ctx["o"], active=ctx["o"])
    op("modpro.curve_array")
    ctx["path"].hide_render = True


add("modpro.curve_array", None, _carray_build, change=_carray, margin=1.15, direction=(0.6, -1.3, 1.2))


def _pipe_scene():
    a = cube(1, scale=(1.6, 1.6, 1.6), loc=(-1.6, 0, 0.8), col=GREY)
    b = cube(1, scale=(1.2, 1.2, 2.2), loc=(1.8, 1.2, 1.1), col=GREY)
    floor = cube(1, scale=(5.6, 4.4, 0.1), loc=(0.1, 0.4, -0.05), col=DARK)
    return {"a": a, "b": b, "floor": floor}


def _pipe_draw(ctx):
    from modpro import pipe as PI
    o = PI.make_pipe(C, [Vector((-0.8, 0, 1.0)), Vector((0.3, 0, 1.0)), Vector((0.3, 1.2, 1.0)),
                         Vector((1.2, 1.2, 1.0))], radius=0.12)
    paint(o, ORANGE)


add("modpro.pipe_draw", None, _pipe_scene, change=_pipe_draw, margin=1.1, direction=(0.8, -1.4, 1.1))


def _pipe_curve_build():
    path = poly_curve([(-1.5, 0, 0), (0, 0, 0), (0, 1.5, 0), (1.2, 1.5, 0.8)], name="Path")
    show_curve(path, 0.03)
    select(path)
    return {"o": path}


def _pipe_curve(ctx):
    o = ctx["o"]
    o.data.bevel_depth = 0
    select(o)
    op("modpro.pipe")
    for x in C.scene.objects:
        if x.type in {'MESH', 'CURVE'} and x.name != "mp_cam":
            paint(x, ORANGE)


add("modpro.pipe", None, _pipe_curve_build, change=_pipe_curve, margin=1.2)


def _cable_scene():
    a = cube(1, scale=(0.8, 0.8, 1.6), loc=(-1.6, 0, 0.8), col=GREY)
    b = cube(1, scale=(0.8, 0.8, 1.6), loc=(1.6, 0.3, 0.8), col=GREY)
    floor = cube(1, scale=(5, 3, 0.1), loc=(0, 0.1, -0.05), col=DARK)
    return {"a": a, "b": b}


def _cable(ctx):
    from modpro import cable as CB
    a = (Vector((-1.2, 0, 1.4)), Vector((1, 0, 0)))
    b = (Vector((1.2, 0.3, 1.4)), Vector((-1, 0, 0)))
    try:
        o = CB.make_cable(C, a, b, radius=0.08)
    except Exception:
        select(ctx["a"], ctx["b"], active=ctx["b"])
        op("modpro.cable_add")
        o = C.active_object
    paint(o, ORANGE)


add("modpro.cable_draw", None, _cable_scene, change=_cable, margin=1.1, direction=(0.6, -1.4, 0.7))


def _cable_add(ctx):
    select(ctx["a"], ctx["b"], active=ctx["b"])
    op("modpro.cable_add")
    for x in C.scene.objects:
        if x.type == 'MESH' and "able" in x.name:
            paint(x, ORANGE)


add("modpro.cable_add", None, _cable_scene, change=_cable_add, margin=1.1, direction=(0.6, -1.4, 0.7))



# ============================================================================ Cuts

def _cut_params(shape='BOX', depth=0.6, through=False, mode='CUT', pts=None, circle=None, z=1.0):
    from modpro import drawcut as DC
    p = DC.default_params()
    p.update(shape=shape, mode=mode, depth=depth, through=through,
             pts=pts or [[-0.5, -0.4], [0.5, -0.4], [0.5, 0.4], [-0.5, 0.4]], circle=circle,
             frame=[list(r) for r in Matrix.Translation((0, 0, z))])
    return p


def _target():
    o = cube(2)
    select(o)
    return {"o": o}


def _drawcut(ctx):
    from modpro import drawcut as DC
    DC.cut_from_params(C, ctx["o"], _cut_params())


add("modpro.draw_cutter", None, _target, change=_drawcut, margin=1.3, direction=(0.8, -1.2, 1.2))


def _repeat_build():
    from modpro import drawcut as DC
    o = cube(2, scale=(1.6, 1, 0.5))
    DC.cut_from_params(C, o, _cut_params(pts=[[-1.2, -0.3], [-0.6, -0.3], [-0.6, 0.3], [-1.2, 0.3]], z=0.5, depth=0.3))
    select(o)
    return {"o": o}


def _repeat(ctx):
    from modpro import drawcut as DC
    for dx in (0.9, 1.8):
        DC.cut_from_params(C, ctx["o"], _cut_params(pts=[[-1.2 + dx, -0.3], [-0.6 + dx, -0.3], [-0.6 + dx, 0.3],
                                                         [-1.2 + dx, 0.3]], z=0.5, depth=0.3))


add("modpro.draw_cutter_repeat", None, _repeat_build, change=_repeat, margin=1.2, direction=(0.6, -1.2, 1.3))


def _instant(ctx):
    from modpro import drawcut as DC
    DC.cut_from_params(C, ctx["o"], _cut_params(shape='CIRCLE', circle=(0.0, 0.0, 0.55), through=True, depth=2.2))


add("modpro.instant_cut", None, _target, change=_instant, margin=1.3, direction=(0.8, -1.2, 1.2))


def _edgecut_build():
    o = cube(2)
    return {"o": o}


def _edgecut_anim_build():
    from modpro import edgetools as ET
    o = cube(2)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.normal_update()
    bm.faces.ensure_lookup_table()
    topf = max(bm.faces, key=lambda f: f.calc_center_median().z)
    data, _ = ET._chain_data(bm, ET.region_border(ET.flat_region(topf)))
    bm.free()
    cut = ET.make_edge_cutter(C, o, data, 0.01, 10, 'ROUND')
    cut.hide_set(True)
    return {"o": o, "cut": cut}


add("modpro.edge_cutter", None, _edgecut_anim_build,
    anim=lambda ctx, t: setattr(ctx["cut"].modpro_edgecut, "width", 0.01 + 0.5 * t), margin=1.35)


def _curvecut_build():
    o = cube(2)
    c = poly_curve([(math.cos(a) * 0.6, math.sin(a) * 0.4, 0.0) for a in [k * math.tau / 24 for k in range(24)]],
                   closed=True, name="Outline")
    c.location.z = 1.0
    show_curve(c, 0.03)
    select(o, c, active=c)
    return {"o": o, "c": c}


def _curvecut(ctx):
    ctx["c"].data.bevel_depth = 0
    select(ctx["o"], ctx["c"], active=ctx["c"])
    op("modpro.curve_cutter")
    ctx["c"].hide_render = True
    for x in C.scene.objects:
        if x is not ctx["o"] and x.type == 'MESH':
            x.hide_render = True


add("modpro.curve_cutter", None, _curvecut_build, change=_curvecut, margin=1.3, direction=(0.8, -1.2, 1.2))

for _k in ('CUBE', 'CYLINDER', 'SLOT', 'SPHERE'):
    add("modpro.add_cutter", {"kind": _k}, _target,
        change=lambda ctx, k=_k: (select(ctx["o"]), op("modpro.add_cutter", kind=k)), margin=1.3,
        direction=(0.8, -1.2, 1.2))


def _tocut_build():
    o = cube(2)
    c = cyl(0.45, 3.0, loc=(0.3, 0.2, 0), col=ORANGE, rot=(0.5, 0, 0))
    select(c, o, active=o)
    return {"o": o, "c": c}


add("modpro.selected_to_cutters", None, _tocut_build,
    change=lambda ctx: (select(ctx["c"], ctx["o"], active=ctx["o"]), op("modpro.selected_to_cutters")), margin=1.2)


def _cut_part():
    from modpro import drawcut as DC
    o = cube(2)
    DC.cut_from_params(C, o, _cut_params(shape='CIRCLE', circle=(0.3, 0.2, 0.5), depth=0.7))
    DC.cut_from_params(C, o, _cut_params(pts=[[-0.9, -0.9], [-0.2, -0.9], [-0.2, -0.3], [-0.9, -0.3]], depth=0.4))
    select(o)
    return {"o": o}


def _toggle(ctx):
    select(ctx["o"])
    op("modpro.toggle_cutters")
    for x in C.scene.objects:
        if x is not ctx["o"] and x.type == 'MESH' and x.name != "mp_cam":
            if not x.hide_get():
                x["mp_show"] = 1
                x.display_type = 'SOLID'
                paint(x, ORANGE)


add("modpro.toggle_cutters", None, _cut_part, change=_toggle, margin=1.3, direction=(0.8, -1.2, 1.2))


def _wired_cut():
    d = _cut_part()
    o = d["o"]
    select(o)
    op("modpro.apply_cutters")
    for x in list(C.scene.objects):
        if x is not o and x.type == 'MESH':
            bpy.data.objects.remove(x)
    wire(o)
    return d


def _after_wire(name, **props):
    def ch(ctx):
        select(ctx["o"])
        op(name, **props)
        overlays_clear()
        a = C.active_object
        wire(a)
    return ch


add("modpro.boolean_cleanup", None, _wired_cut, change=_after_wire("modpro.boolean_cleanup"), margin=1.3,
    direction=(0.8, -1.2, 1.2))


def _seam_build():
    o = cube(2)
    c = cyl(0.5, 1.2, loc=(0.2, 0.1, 1.0), col=ORANGE)
    select(o)
    m = o.modifiers.new("Boolean", 'BOOLEAN')
    m.object = c
    m.operation = 'DIFFERENCE'
    c.hide_set(True)
    return {"o": o}


add("modpro.seam_bevel", None, _seam_build, change=lambda ctx: (select(ctx["o"]), op("modpro.seam_bevel")),
    margin=1.3, direction=(0.8, -1.2, 1.2))


def _blendu_build():
    a = cube(1.6)
    b = cyl(0.45, 1.4, loc=(0.4, 0.0, 1.0), col=BLUE)
    select(b, a, active=a)
    return {"a": a, "b": b}


def _blendu(ctx):
    select(ctx["b"], ctx["a"], active=ctx["a"])
    op("modpro.blend_union")


add("modpro.blend_union", None, _blendu_build, change=_blendu, margin=1.25, direction=(1.0, -1.25, 0.6))


def _qcage(ctx):
    select(ctx["o"])
    op("modpro.quad_cage")
    overlays_clear()
    a = C.active_object
    paint(a, BLUE)
    wire(a)


def _wired_block():
    o = _block()
    wire(o)
    return {"o": o}


add("modpro.quad_cage", None, _wired_block, change=_qcage, margin=1.3, direction=(0.8, -1.2, 1.2))


def _qback_build():
    d = _wired_block()
    select(d["o"])
    op("modpro.quad_cage")
    overlays_clear()
    a = C.active_object
    paint(a, BLUE)
    wire(a)
    d["cage"] = a
    return d


def _qback(ctx):
    select(ctx["cage"])
    op("modpro.quad_cage_back")
    overlays_clear()
    for x in C.scene.objects:
        if x.type == 'MESH' and not x.hide_get():
            wire(x)


add("modpro.quad_cage_back", None, _qback_build, change=_qback, margin=1.3, direction=(0.8, -1.2, 1.2))


def _pl(rivets=False, hatch=False):
    def ch(ctx):
        from modpro import panellines as PL
        o = ctx["o"]
        if hatch:
            pts = [Vector((-0.6, -0.5, 1)), Vector((0.6, -0.5, 1)), Vector((0.6, 0.5, 1)), Vector((-0.6, 0.5, 1))]
        else:
            pts = [Vector((-1, -0.3, 1)), Vector((0.1, -0.3, 1)), Vector((0.5, 0.4, 1)), Vector((1, 0.4, 1))]
        # rivets: about 3× the automatic sizes (the Settings card's Width / Rivet Size / Spacing): the automatic
        # ones (8 mm groove, 6 mm rivets on a 2 m block) are under 2 px at 224
        kw = dict(width=0.02, depth=0.012, rivet_size=0.024, rivet_spacing=0.1, rivet_offset=0.05) if rivets else {}
        c = PL.make_panel_line(C, o, pts, closed=hatch, hatch=hatch, rivets=rivets, **kw)
        if c is not None:
            c.hide_render = True
        if rivets:
            r = next((x for x in C.scene.objects if x.name.startswith("Panel Line Rivets")), None)
            if r is not None:
                paint(r, STEEL)
            _groove_lines(o, pts, kw["width"])
    return ch


def _groove_lines(o, pts, width):
    """The groove drawn dark along its line: its floor faces up like the top, so a 1.6 cm groove shades like the
    surface around it (the cut is there: the part's evaluated mesh has it)."""
    mw = o.matrix_world
    w = [mw @ (p + Vector((0, 0, 0.001))) for p in pts]
    return tubes(list(zip(w[:-1], w[1:])), DARK, r=width / 2, name="groove")


for _pp, _kw in (({}, {}), ({"hatch": True}, {"hatch": True})):
    add("modpro.panel_line_draw", _pp or None, _target, change=_pl(**_kw), margin=1.3, direction=(0.6, -1.0, 1.4))
# with rivets: a close-up on the bend of the line, looking down at the top (rivets are a few mm on a 2 m block)
_PL_PTS = [Vector((-1, -0.3, 1)), Vector((0.1, -0.3, 1)), Vector((0.5, 0.4, 1)), Vector((1, 0.4, 1))]


def _pl_rivet_build():
    """The part and, in orange, the line you click (it becomes the groove)."""
    d = _target()
    w = [p + Vector((0, 0, 0.004)) for p in _PL_PTS]
    tubes(list(zip(w[:-1], w[1:])), ORANGE, r=0.008, name="clicks")
    return d


add("modpro.panel_line_draw", {"rivets": True}, _pl_rivet_build,
    change=lambda ctx: (overlays_clear(), _pl(rivets=True)(ctx)),
    box=((-0.3, -0.62, 0.95), (0.95, 0.6, 1.0)), margin=1.0, direction=(0.5, -1.0, 1.05), orbit=20)


def _plc_build():
    o = cube(2)
    c = poly_curve([(-1, -0.3, 1.0), (0.1, -0.3, 1.0), (0.5, 0.4, 1.0), (1, 0.4, 1.0)], name="Line")
    show_curve(c, 0.03)
    select(o, c, active=o)
    return {"o": o, "c": c}


def _plc(ctx):
    ctx["c"].data.bevel_depth = 0
    select(ctx["c"], ctx["o"], active=ctx["o"])
    op("modpro.panel_line_from_curve")
    ctx["c"].hide_render = True


add("modpro.panel_line_from_curve", None, _plc_build, change=_plc, margin=1.3, direction=(0.6, -1.0, 1.4))


def _emb(mode, source):
    def b():
        o = cube(2, scale=(1.4, 1, 0.4))
        d = {"o": o}
        if source == 'LOGO':
            from modpro import shape as SH
            lg = SH.make_shape(C, Matrix.Translation((0, 0, 0.41)), 'STAR', radius=0.6, output='CURVE',
                               extra={"sides": 5, "inner": 0.45})
            show_curve(lg, 0.02)
            d["logo"] = lg
            select(lg, o, active=o)
        else:
            select(o)
        return d

    def ch(ctx):
        from modpro import emboss as EM
        o = ctx["o"]
        if source == 'LOGO':
            ctx["logo"].data.bevel_depth = 0
            select(ctx["logo"], o, active=o)
            r = op("modpro.emboss", mode=mode, source=source)
            ctx["logo"]["mp_show"] = 1         # the emboss reads it: it must stay in the render (no surface itself)
            ctx["logo"].data.bevel_depth = 0
        else:
            EM.add_emboss(C, o, Vector((0, 0, 0.4)), Vector((0, 0, 1)), engrave=mode == 'ENGRAVE', text="MAKO")
    add("modpro.emboss", {"mode": mode, "source": source}, b, change=ch, margin=1.2, direction=(0.3, -1.2, 1.3),
        orbit=14)


_emb('RAISE', 'TEXT')
_emb('ENGRAVE', 'TEXT')


def _emb_logo_build():
    """A star logo curve over the top of a slab. Its orange outline (a display copy) shows the curve you selected."""
    from modpro import shape as SH
    o = cube(2, scale=(1.4, 1, 0.4))
    lg = SH.make_shape(C, Matrix.Translation((0, 0, 0.42)), 'STAR', radius=0.7, output='CURVE',
                       extra={"sides": 5, "inner": 0.45})
    lg.data.bevel_depth = 0.0
    ln = lg.copy()
    ln.data = lg.data.copy()
    C.collection.objects.link(ln)
    ln["mp_overlay"] = 1
    show_curve(ln, 0.024, ORANGE)
    lg.hide_render = True
    # Emboss without a mouse (Enter / right click) places it at the 3D cursor's nearest point of the part: the
    # cursor at the world centre is as near the bottom as the top, and the logo went under the slab (why this clip
    # was missing). The cursor goes over the top, where you'd put it.
    C.scene.cursor.location = (0, 0, 1.0)
    select(lg, o, active=o)
    return {"o": o, "logo": lg, "line": ln}


def _emb_logo(ctx):
    o = ctx["o"]
    select(ctx["logo"], o, active=o)
    op("modpro.emboss", mode='RAISE', source='LOGO')
    ctx["line"].hide_render = True
    ctx["line"].hide_set(True)
    from modpro import emboss as EM
    ctx["mod"] = EM.emboss_mods(o)[-1]
    ctx["h"] = EM.get_input(ctx["mod"], "Height")


def _emb_logo_rise(k):
    """Frames after the click: the logo rises to the Height the operator gave it (a growing-in, then it holds)."""
    def fn(ctx):
        from modpro import emboss as EM
        EM.set_input(ctx["mod"], "Height", ctx["h"] * EMB_LOGO_H * k)
        ctx["o"].update_tag()
    return fn


EMB_LOGO_H = 1.0
add("modpro.emboss", {"mode": 'RAISE', "source": 'LOGO'}, _emb_logo_build, change=lambda ctx: (_emb_logo(ctx), _emb_logo_rise(0.35)(ctx)),
    steps=[(HOLD + 1, _emb_logo_rise(0.7)), (HOLD + 2, _emb_logo_rise(1.0))], margin=1.1,
    direction=(0.35, -1.2, 0.85), orbit=16)


def _sec_build():
    a = cube(2, col=BLUE)
    b = cyl(0.5, 2.6, col=GREY)
    select(a)
    for x in C.selected_objects:
        x.select_set(False)
    return {"a": a, "b": b}


def _sec_hide_plane():
    from modpro import section as SC
    p = SC.section_plane()
    if p is not None:
        p.hide_render = True
    return p


for _ax in "XYZ":
    add("modpro.section", {"axis": _ax, "action": 'ADD'}, _sec_build,
        change=lambda ctx, ax=_ax: (op("modpro.section", axis=ax, action='ADD'), _sec_hide_plane()),
        margin=1.3, direction=(1.3, -1, 0.8))


def _sec_on():
    d = _sec_build()
    op("modpro.section", axis='X', action='ADD')
    _sec_hide_plane()
    return d


add("modpro.section", {"action": 'FLIP'}, _sec_on,
    change=lambda ctx: (op("modpro.section", action='FLIP'), _sec_hide_plane()), margin=1.3, direction=(0.1, -1.6, 0.8),
    orbit=40)
add("modpro.section", {"action": 'TOGGLE'}, _sec_on,
    change=lambda ctx: (op("modpro.section", action='TOGGLE'), _sec_hide_plane()), margin=1.3, direction=(1.3, -1, 0.8))
add("modpro.section", {"action": 'REMOVE'}, _sec_on,
    change=lambda ctx: op("modpro.section", action='REMOVE'), margin=1.3, direction=(1.3, -1, 0.8))


def _sec_outline(ctx):
    op("modpro.section_outline")
    for x in C.scene.objects:
        if x.type == 'CURVE':
            x["mp_show"] = 1
            show_curve(x, 0.03, ORANGE)
    for x in (ctx["a"], ctx["b"]):
        x.hide_render = True
        x["mp_noframe"] = 1


add("modpro.section_outline", None, _sec_on, change=_sec_outline, margin=1.3, direction=(1.3, -1, 0.8))


# ============================================================================ Finish

def _block():
    """A blockout with a cut corner: hard edges at several angles."""
    o = cube(2)
    bm = editmode(o)
    bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs(ecenter(e).z - 1) < 1e-3 and ecenter(e).x > 0.5],
                    offset=0.6, segments=1, affect='EDGES', profile=0.5)
    bmesh.update_edit_mesh(o.data)
    objmode()
    select(o)
    return o


def _blk():
    return {"o": _block()}


def _obj_op(name, **props):
    return lambda ctx: (select(ctx["o"]), op(name, **props))


def _bevel_lit(name, **props):
    """The tool, then the faces its bevel made in orange (the bevel's own 'Material' slot: a display choice of the
    clip, the result is the same): a 3 cm bevel on a 2 m block is 6 px at 224, the colour makes it read."""
    def ch(ctx):
        o = ctx["o"]
        select(o)
        op(name, **props)
        paint(o, ORANGE, slot=1)
        for m in o.modifiers:
            if m.type == 'BEVEL':
                m.material = 1
    return ch


# close-up on the cut corner: hard edges meeting at three angles, where the bevel shows best
_CORNER = ((0.1, -1.0, 0.0), (1.0, -0.3, 1.0))
add("modpro.sharpen", None, _blk, change=_bevel_lit("modpro.sharpen"), box=_CORNER, margin=1.3,
    direction=(1.0, -0.8, 0.75), orbit=18)
add("modpro.finish", None, _blk, change=_bevel_lit("modpro.finish"), box=_CORNER, margin=1.3,
    direction=(1.0, -0.8, 0.75), orbit=18)
add("modpro.clean_bevel", None, lambda: {"o": _cut_part()["o"]}, change=_obj_op("modpro.clean_bevel"), margin=1.3,
    direction=(0.8, -1.2, 1.2))


def _sharpened():
    o = _block()
    op("modpro.sharpen")
    return {"o": o}


add("modpro.sharpen_step", None, _sharpened, change=_bevel_lit("modpro.sharpen_step"), box=_CORNER, margin=1.3,
    direction=(1.0, -0.8, 0.75), orbit=18)       # the old bevel is applied (blue), the new, smaller one is orange
add("modpro.sharpen_clear", None, _sharpened, change=_obj_op("modpro.sharpen_clear"), margin=1.3)


def _bw_anim_build():
    o = _block()
    op("modpro.sharpen")
    return {"o": o, "mods": [m for m in o.modifiers if m.type == 'BEVEL']}


def _bw_anim(ctx, t):
    for m in ctx["mods"]:
        m.width = 0.02 + 0.2 * t


add("modpro.bevel_width", None, _bw_anim_build, anim=_bw_anim, margin=1.3)

ed("modpro.variable_bevel", None, lambda: cube(2), edges_where(lambda e: abs(ecenter(e).z - 1) < 1e-3), how='edges',
   margin=1.35, call=lambda o: op("modpro.variable_bevel", width=0.35, segments=4))
ed("modpro.vertex_bevel", None, lambda: cube(2), verts_where(lambda v: v.co.z > 0), how='verts', margin=1.35,
   call=lambda o: op("modpro.vertex_bevel", width=0.6, segments=4))


def _chamf_strip(o):
    return lambda f: 0.2 < f.normal.x < 0.95 and f.normal.z > 0.2


def _filleted():
    o = cube(2)
    bm = editmode(o)
    bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs(ecenter(e).z - 1) < 1e-3 and ecenter(e).x > 0.5],
                    offset=0.6, segments=6, affect='EDGES', profile=0.5)
    bmesh.update_edit_mesh(o.data)
    objmode()
    return o


ed("modpro.to_fillet", None, _chamfered_block, faces_where(lambda f: 0.2 < f.normal.x < 0.95 and f.normal.z > 0.2),
   wire_on=True, margin=1.35, direction=(1.2, -1.0, 0.6))
ed("modpro.to_chamfer", None, _filleted, faces_where(lambda f: 0.05 < f.normal.x < 0.99 and f.normal.z > 0.05),
   wire_on=True, margin=1.35, direction=(1.2, -1.0, 0.6))
ed("modpro.unchamfer", None, _chamfered_block, faces_where(lambda f: 0.2 < f.normal.x < 0.95 and f.normal.z > 0.2),
   wire_on=True, margin=1.35, direction=(1.2, -1.0, 0.6))
ed("modpro.strip_width", None, _chamfered_block, faces_where(lambda f: 0.2 < f.normal.x < 0.95 and f.normal.z > 0.2),
   wire_on=True, margin=1.35, direction=(1.2, -1.0, 0.6),
   call=lambda o: op("modpro.strip_width", **({"scale": 0.4} if "scale" in
                                               bpy.ops.modpro.strip_width.get_rna_type().properties else {})))
def _vfillet_call(o):
    from modpro import vfillet as VF
    op("modpro.variable_fillet")
    objmode()
    st = o.modpro_vfillet
    st.radius_start, st.radius_end = 0.05, 0.8
    VF.refresh(o)


ed("modpro.variable_fillet", None, lambda: cube(2), edges_where(lambda e: abs(ecenter(e).z - 1) < 1e-3 and
                                                               abs(ecenter(e).y + 1) < 1e-3), how='edges', margin=1.35,
   call=_vfillet_call, direction=(0.6, -1.4, 0.9))


def _vf_build():
    o = cube(2)
    sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3 and abs(ecenter(e).y + 1) < 1e-3)
    _vfillet_call(o)
    sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3 and abs(ecenter(e).y + 1) < 1e-3)
    objmode()
    return {"o": o}


def _vf_clear_build():
    """The filleted edge with its rows of bevel edges drawn (dark) and the selected chain in orange. Headless the
    Clear did work (the bevel's weights go to 0); what hid it was the shading: the fillet makes the chain's faces
    smooth and Clear leaves them smooth, so the sharp corner still shades round. The wire and the silhouette show
    the fillet go."""
    d = _vf_build()
    o = d["o"]
    wire_eval(o)
    edge_lines(o, lambda e, me: e.select, ORANGE, r=0.026, name="chain")
    select(o)
    return d


def _vf_clear(ctx):
    o = ctx["o"]
    editmode(o)
    op("modpro.variable_fillet", clear=True)
    objmode()
    overlays_clear()
    wire_eval(o)
    edge_lines(o, lambda e, me: e.select, ORANGE, r=0.026, name="chain")


add("modpro.variable_fillet", {"clear": True}, _vf_clear_build, change=_vf_clear, margin=1.3,
    direction=(1.0, -1.25, 0.7))


def _subd_cube():
    o = cube(2)
    m = o.modifiers.new("Subdivision", 'SUBSURF')
    m.levels = m.render_levels = 2
    select(o)
    return o


def _sl(ctx):
    select(ctx["o"])
    op("modpro.support_loops")
    overlays_clear()
    wire(ctx["o"])


def _sl_build():
    o = _block()
    m = o.modifiers.new("Subdivision", 'SUBSURF')
    m.levels = m.render_levels = 2
    wire(o)
    return {"o": o}


add("modpro.support_loops", None, _sl_build, change=_sl, margin=1.3)


def _crease_build(selected):
    def b():
        o = _subd_cube()
        if selected:
            sel_edges(o, lambda e: abs(ecenter(e).z - 1) < 1e-3)
            objmode()
            edge_lines(o, selected_edge, ORANGE, r=0.02)
        else:
            for e in o.data.edges:
                o.data.edges[e.index].use_edge_sharp = True if hasattr(e, "use_edge_sharp") else False
            a = o.data.attributes.get("sharp_edge") or o.data.attributes.new("sharp_edge", 'BOOLEAN', 'EDGE')
            for i in range(len(o.data.edges)):
                a.data[i].value = True
            show_marks(o)
        return {"o": o}
    return b


def _crease(source):
    def ch(ctx):
        o = ctx["o"]
        if source == 'SELECTED':
            editmode(o)
        else:
            select(o)
        op("modpro.crease_set_new", source=source)
        objmode()
        show_marks(o)
    return ch


add("modpro.crease_set_new", {"source": 'SELECTED'}, _crease_build(True), change=_crease('SELECTED'), margin=1.3)
add("modpro.crease_set_new", {"source": 'HARD'}, _crease_build(False), change=_crease('HARD'), margin=1.3)


def _sp_build():
    o = _block()
    m = o.modifiers.new("Subdivision", 'SUBSURF')
    m.levels = m.render_levels = 2
    m.show_viewport = False
    return {"o": o}


def _sp_build_on():
    d = _sp_build()
    d["o"].modifiers[-1].show_viewport = True
    return d


def _sp(mode):
    def ch(ctx):
        select(ctx["o"])
        op("modpro.smooth_preview", mode=mode)
        if mode == '1':                  # the view shows the cage only (the Subdivision's viewport switch)
            for m in ctx["o"].modifiers:
                if m.type == 'SUBSURF':
                    m.show_viewport = False
        overlays_clear()
        if mode in ('1', '2'):
            wire(ctx["o"], (0.85, 0.87, 0.9), 0.01)
    return ch


add("modpro.smooth_preview", {"mode": '1'}, _sp_build_on, change=_sp('1'), margin=1.3)
add("modpro.smooth_preview", {"mode": '2'}, _sp_build, change=_sp('2'), margin=1.3)
add("modpro.smooth_preview", {"mode": '3'}, _sp_build, change=_sp('3'), margin=1.3)


def _shade_build(start):
    def b():
        o = cyl(0.8, 1.6, verts=12)
        bm = editmode(o)
        bmesh.ops.bevel(bm, geom=[e for e in bm.edges if abs(ecenter(e).z - 0.8) < 1e-3 and
                                  len(e.link_faces) == 2 and abs(e.link_faces[0].normal.z - e.link_faces[1].normal.z) > 0.5],
                        offset=0.15, segments=2, affect='EDGES', profile=0.5)
        bmesh.update_edit_mesh(o.data)
        objmode()
        for p_ in o.data.polygons:
            p_.use_smooth = start
        select(o)
        return {"o": o}
    return b


add("modpro.shade", {"mode": 'AUTO'}, _shade_build(False), change=_obj_op("modpro.shade", mode='AUTO'), margin=1.3)
add("modpro.shade", {"mode": 'SMOOTH'}, _shade_build(False), change=_obj_op("modpro.shade", mode='SMOOTH'), margin=1.3)
add("modpro.shade", {"mode": 'FLAT'}, _shade_build(True), change=_obj_op("modpro.shade", mode='FLAT'), margin=1.3)


def _mod_build(kind):
    def b():
        if kind == 'MIRROR':
            o = _lopsided('X', True)
            bm = editmode(o)
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.x < -1e-4], context='VERTS')
            bmesh.update_edit_mesh(o.data)
            objmode()
            o.location.x = 0.0
        elif kind == 'SOLIDIFY':
            o = grid(6, 6, 2.0)
            for v in o.data.vertices:
                v.co.z = 0.3 * math.sin(v.co.x * 2)
        elif kind == 'WEIGHTED_NORMAL':
            o = _block()
            bm = editmode(o)
            bmesh.ops.bevel(bm, geom=bm.edges[:], offset=0.12, segments=2, affect='EDGES', profile=0.5)
            bmesh.update_edit_mesh(o.data)
            objmode()
            for p_ in o.data.polygons:
                p_.use_smooth = True
        elif kind == 'ARRAY':
            o = cube(0.8)
        else:
            o = _block()
        d = {"o": o}
        if kind == 'BOOLEAN':
            d["c"] = cyl(0.5, 3, loc=(0.3, 0, 0.3), col=ORANGE)
        select(o)
        return d

    def ch(ctx):
        o = ctx["o"]
        select(o)
        op("modpro.add_modifier", type=kind)
        m = o.modifiers[-1]
        if kind == 'BOOLEAN' and getattr(m, "object", 1) is None:
            m.object = ctx["c"]
            ctx["c"].hide_render = True
        if kind == 'SOLIDIFY':
            m.thickness = max(m.thickness, 0.2)
        if kind == 'ARRAY':
            m.count = max(m.count, 4)
    return b, ch


for _t in ('BEVEL', 'WEIGHTED_NORMAL', 'SUBSURF', 'MIRROR', 'SOLIDIFY', 'ARRAY', 'BOOLEAN'):
    _b, _c = _mod_build(_t)
    add("modpro.add_modifier", {"type": _t}, _b, change=_c, margin=1.3)


def _checker_view(o):
    """Show the part's UVs: a UV grid image through its UV map."""
    img = bpy.data.images.get("mp_uvgrid") or bpy.data.images.new("mp_uvgrid", 512, 512)
    img.generated_type = 'COLOR_GRID'
    m = bpy.data.materials.new("mp_checker")
    m.use_nodes = True
    nt = m.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.links.new(tex.outputs[0], nt.nodes["Principled BSDF"].inputs[0])
    o.data.materials.clear()
    o.data.materials.append(m)
    C.scene.display.shading.color_type = 'TEXTURE'


def _uv_build():
    o = _block()
    for uv in list(o.data.uv_layers):
        o.data.uv_layers.remove(uv)
    o.data.uv_layers.new(name="UVMap")
    for l in o.data.uv_layers[0].data:
        l.uv = (0.5, 0.5)
    _checker_view(o)
    return {"o": o}


def _uv(name, **props):
    def ch(ctx):
        select(ctx["o"])
        op(name, **props)
        _checker_view(ctx["o"])
        if name == "modpro.auto_seams_uv":
            show_marks(ctx["o"])
    return ch


add("modpro.auto_seams_uv", None, _uv_build, change=_uv("modpro.auto_seams_uv"), margin=1.3)
for _m in ('AUTO', 'SMART', 'BOX'):
    add("modpro.auto_uv", {"method": _m}, _uv_build, change=_uv("modpro.auto_uv", method=_m), margin=1.3)


def _uvc(ctx):
    select(ctx["o"])
    op("modpro.uv_checker")
    C.scene.display.shading.color_type = 'TEXTURE'


add("modpro.uv_checker", None, _blk, change=_uvc, margin=1.3)


def _weld_scene():
    plate = cube(1, scale=(1.2, 1.2, 0.08), col=STEEL)
    tube = cyl(0.2, 0.8, loc=(0, 0, 0.3), verts=48, col=STEEL)
    select(plate, tube, active=tube)
    return {"plate": plate, "tube": tube}


def _weld_tee():
    """A rib standing on a plate (a T-joint): two straight seams, open at the plate's edge."""
    plate = cube(1, scale=(1.2, 1.2, 0.08), col=STEEL)
    rib = cube(1, scale=(1.2, 0.08, 0.6), loc=(0, 0, 0.3), col=STEEL)
    select(plate, rib, active=rib)
    return {"plate": plate, "tube": rib}


def _weld_style(style):
    def ch(ctx):
        from modpro import weld as WL
        select(ctx["plate"], ctx["tube"], active=ctx["tube"])
        op("modpro.weld", style=style)
        w = C.active_object
        paint(w, ORANGE)
        m = WL.weld_mod(w)
        try:          # the automatic bead is 1 cm on this 1.2 m plate: the Bead Size a user sets for a thick seam
            WL.set_input(m, "Bead Size", 0.03 if style == 'BEADS' else 0.045)
        except Exception:
            pass
    if style == 'BEADS':
        add("modpro.weld", {"style": style}, _weld_scene, change=ch, margin=0.9, direction=(1, -1.3, 0.9),
            frame=lambda ctx: [ctx["plate"], ctx["tube"]])
    else:             # Smooth / Square: a T-joint seen from the end of the seam, where the bead's section shows
        def ch2(ctx):
            from modpro import weld as WL
            select(ctx["plate"], ctx["tube"], active=ctx["tube"])
            op("modpro.weld", style=style)
            WL.set_input(WL.weld_mod(C.active_object), "Bead Size", 0.045)
        add("modpro.weld", {"style": style}, _weld_tee, change=ch2, box=((0.3, -0.32, -0.05), (0.62, 0.32, 0.4)),
            margin=1.15, direction=(1.0, -0.4, 0.3), orbit=14)


for _s in ('BEADS', 'SMOOTH', 'SQUARE'):
    _weld_style(_s)


def _decal(ctx):
    from modpro import decals as DC
    for preset, loc in (('PANEL_LINE', (-0.4, -1.0, 0.2)), ('VENT', (0.4, -1.0, 0.3))):
        try:
            DC.make_decal(C, ctx["o"], Vector(loc), Vector((0, -1, 0)), preset=preset, size=0.6)
        except Exception:
            DC.make_decal(C, ctx["o"], Vector(loc), Vector((0, -1, 0)), size=0.6)
    C.scene.display.shading.color_type = 'MATERIAL'


add("modpro.decal_place", None, _target, change=_decal, margin=1.3, direction=(0.5, -1.4, 0.5))


def _studio(look=None):
    def ch(ctx):
        select(ctx["o"])
        op("modpro.studio", **({"look": look} if look else {}))
        C.scene.render.engine = 'BLENDER_WORKBENCH'       # the clip shows its lights' backdrop and set, in Workbench
        C.scene.display.shading.color_type = 'MATERIAL'
        for m in bpy.data.materials:                      # Workbench shows the viewport colour: give it the shader's
            if m.use_nodes and m.node_tree and not m.name.startswith("c0") and not m.name.startswith("c1"):
                bsdf = next((n for n in m.node_tree.nodes if n.type in {'BSDF_PRINCIPLED', 'BSDF_DIFFUSE'}), None)
                if bsdf is not None:
                    m.diffuse_color = tuple(bsdf.inputs[0].default_value)
        cam = bpy.data.objects.get("mp_cam")
        if cam is not None:
            C.scene.camera = cam
    return ch


add("modpro.studio", None, _blk, change=_studio(), margin=1.0)
for _l in ('GREY', 'DARK', 'WHITE'):
    add("modpro.studio", {"look": _l}, _blk, change=_studio(_l), margin=1.0)



# ============================================================================ Retopo

def _sculpt():
    """A dense, lumpy triangle mesh (a sculpt / scan)."""
    objmode()
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=5, radius=1.0)
    o = C.active_object
    for v in o.data.vertices:
        n = v.co.normalized()
        v.co = n * (1 + 0.12 * math.sin(4 * n.x) * math.cos(3 * n.y) + 0.25 * max(0, n.z) ** 3)
    for p_ in o.data.polygons:
        p_.use_smooth = True
    return paint(o, GREY)


def _retopo_build(what):
    def b():
        o = _sculpt() if what == "sculpt" else _block()
        if what == "tris":
            bm = editmode(o)
            bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
            bmesh.ops.triangulate(bm, faces=bm.faces[:])
            bmesh.update_edit_mesh(o.data)
            objmode()
            wire(o)
        select(o)
        return {"o": o}
    return b


def _retopo_op(name, hide_src=True):
    def ch(ctx):
        src = ctx["o"]
        select(src)
        op(name)
        a = C.active_object
        overlays_clear()
        if a is not src and hide_src:
            src.hide_render = True
        paint(a, BLUE)
        wire(a)
    return ch


add("modpro.auto_quads", None, _retopo_build("sculpt"), change=_retopo_op("modpro.auto_quads"), margin=1.25)
add("modpro.smart_retopo", None, _retopo_build("block"), change=_retopo_op("modpro.smart_retopo"), margin=1.3)
add("modpro.clean_to_quads", None, _retopo_build("tris"), change=_retopo_op("modpro.clean_to_quads"), margin=1.3)


def _live_grid(noisy=False, wave=False):
    def b():
        s = sphere(1.0, col=GREY, seg=48, rings=24)
        select(s)
        op("modpro.make_live")
        g = grid(8, 8, 1.3, loc=(0, 0, 0.0))
        for v in g.data.vertices:
            x, y = v.co.x, v.co.y
            if noisy:
                x += 0.06 * math.sin(17 * v.co.y + 3 * v.co.x)
                y += 0.06 * math.cos(13 * v.co.x)
            z = math.sqrt(max(0.0, 1.0 - x * x - y * y))
            v.co = Vector((x, y, z))
        paint(g, BLUE)
        wire(g)
        s.scale = (0.98, 0.98, 0.98)
        return {"s": s, "o": g}
    return b


def _ed_all(name, **props):
    def ch(ctx):
        o = ctx["o"]
        editmode(o)
        bpy.ops.mesh.select_all(action='SELECT')
        op(name, **props)
        objmode()
        overlays_clear()
        wire(o)
    return ch


add("modpro.retopo_relax", None, _live_grid(noisy=True), change=_ed_all("modpro.retopo_relax"), margin=1.2,
    direction=(0.3, -0.8, 1.6))


def _quaddraw_build():
    s = sphere(1.0, col=GREY, seg=48, rings=24)
    select(s)
    op("modpro.make_live")
    return {"s": s}


def _quaddraw(ctx):
    """Quad Draw lays quads on the Live surface: here a strip of them, stuck to it like the tool does."""
    g = grid(8, 4, 1.5, loc=(0, 0, 1.2))
    g.scale.y = 0.5
    bpy.ops.object.transform_apply(scale=True)
    paint(g, BLUE)
    editmode(g)
    bpy.ops.mesh.select_all(action='SELECT')
    op("modpro.live_stick_selection")
    objmode()
    wire(g)
    ctx["s"].scale = (0.98, 0.98, 0.98)


add("modpro.quad_draw", None, _quaddraw_build, change=_quaddraw, margin=1.2, direction=(0.4, -1.0, 1.3))


def _stick_build():
    s = sphere(1.0, col=GREY, seg=48, rings=24)
    select(s)
    op("modpro.make_live")
    parts = [cube(0.4, loc=(x, y, 1.8), col=BLUE) for x, y in ((-0.4, 0.1), (0.2, -0.3), (0.45, 0.35))]
    select(*parts)
    return {"s": s, "p": parts}


add("modpro.stick_to_live", None, _stick_build,
    change=lambda ctx: (select(*ctx["p"]), op("modpro.stick_to_live")), margin=1.2, direction=(1.0, -1.25, 0.5))


def _flow_build():
    o = cyl(1.0, 2.0, verts=24)
    bm = editmode(o)
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1],
                              cuts=3)
    bmesh.update_edit_mesh(o.data)
    objmode()
    for v in o.data.vertices:              # a bulge the middle loop doesn't follow
        if abs(v.co.z) < 0.9:
            k = 1 + 0.35 * math.cos(v.co.z * 1.6)
            v.co.x *= k
            v.co.y *= k
        if abs(v.co.z) < 0.05:
            v.co.x /= 1.35
            v.co.y /= 1.35
    sel_edges(o, lambda e: abs(ecenter(e).z) < 0.05 and abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-3)
    objmode()
    for p_ in o.data.polygons:
        p_.use_smooth = True
    wire(o)
    return {"o": o}


def _flow(ctx):
    editmode(ctx["o"])
    op("modpro.edit_edge_flow")
    objmode()
    overlays_clear()
    wire(ctx["o"])


add("modpro.edit_edge_flow", None, _flow_build, change=_flow, margin=1.3, direction=(1.0, -1.25, 0.4))


def _patch_build():
    o = grid(6, 6, 2.0)
    bm = editmode(o)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if abs(f.calc_center_median().x) < 0.5 and
                               abs(f.calc_center_median().y) < 0.5], context='FACES')
    bmesh.update_edit_mesh(o.data)
    objmode()
    wire(o)
    return {"o": o}


def _patch(ctx):
    o = ctx["o"]
    from modpro import patterns as PT
    bm = editmode(o)
    loops = PT.border_loops(bm)
    ring = min(loops, key=len)
    idx = [v.index for v in ring]
    cand = PT.candidates([o.matrix_world @ v.co for v in ring] if False else [v.co.copy() for v in ring])
    pick = next((c for c in cand if c.get("poles")), cand[0]) if cand else None
    PT.fill_border(C, o, idx, pick, live=False)
    bmesh.update_edit_mesh(o.data)
    objmode()
    overlays_clear()
    wire(o)


add("modpro.patch_pattern_modal", None, _patch_build, change=_patch, margin=1.2, direction=(0.4, -1.0, 1.4))


def _mirror_id_build():
    o = _lopsided('X', True)
    select(o)
    return {"o": o}


add("modpro.mirror_topology", None, _mirror_id_build, change=_obj_op("modpro.mirror_topology"), margin=1.3,
    direction=(0.2, -1.4, 0.8))


def _transfer_build():
    a = subcube(1)
    b = subcube(1, col=GREY)
    for v in b.data.vertices:
        if v.co.z > 0.5:
            v.co.z += 0.6
            v.co.x *= 0.6
    b.location.x = 3.0
    select(b, a, active=a)
    return {"a": a, "b": b}


add("modpro.transfer_by_id", None, _transfer_build,
    change=lambda ctx: (select(ctx["b"], ctx["a"], active=ctx["a"]), op("modpro.transfer_by_id")), margin=1.2)


# ============================================================================ Measure

def _size_build():
    o = cube(1.0)
    select(o)
    return {"o": o}


add("modpro.set_real_size", None, _size_build,
    change=lambda ctx: (select(ctx["o"]), op("modpro.set_real_size", size=1.8)), margin=1.3,
    frame=lambda ctx: [ctx["o"]])


def _human(ctx):
    select(ctx["o"])
    op("modpro.size_reference")
    for x in C.scene.objects:
        if x is not ctx["o"] and x.type in {'MESH', 'CURVE'}:
            x["mp_show"] = 1
            x.display_type = 'SOLID'
            paint(x, GREY)


add("modpro.size_reference", None, lambda: {"o": cube(1.0, loc=(1.2, 0, 0.5))}, change=_human, margin=1.15,
    direction=(0.6, -1.4, 0.5), frame=lambda ctx: [x for x in C.scene.objects if x.type == 'MESH' and x.name != "mp_cam"])


# ============================================================================ Scatter

def _ground(sel=None, size=4.0):
    o = grid(12, 12, size, col=(0.2, 0.36, 0.62))
    for v in o.data.vertices:
        v.co.z = 0.0375 * size * math.sin(v.co.x * 5.2 / size) * math.cos(v.co.y * 4.4 / size)
    select(o)
    return o


def _scat_build(where=None, sel=None, srcs=False, vg=False, size=4.0):
    def b():
        o = _ground(size=size)
        d = {"o": o}
        if vg:
            g = o.vertex_groups.new(name="Paint")
            g.add([v.index for v in o.data.vertices if v.co.x > 0], 1.0, 'REPLACE')
            o.vertex_groups.active = g
        if sel:
            sel_faces(o, sel) if where != 'EDGES' else sel_edges(o, sel)
            objmode()
            if where == 'EDGES':
                edge_lines(o, selected_edge, ORANGE, r=0.006 * size)
            else:
                hilite_selected(o)
        if srcs:
            d["s"] = [sphere(0.15, loc=(-2.6, -1.2, 0.2), col=GREEN), cyl(0.12, 0.3, loc=(-2.6, -0.6, 0.2), col=ORANGE)]
            select(*d["s"], o, active=o)
        return d
    return b


def _scat_op(name, edit=False, **props):
    def ch(ctx):
        o = ctx["o"]
        if ctx.get("s"):
            select(*ctx["s"], o, active=o)
        else:
            select(o)
        if edit:
            bpy.ops.object.mode_set(mode='EDIT')
        op(name, **props)
        objmode()
        overlays_clear()
        for x in ctx.get("s", []):        # they stay in the picture: the copies are instances of them
            x["mp_show"] = 1
    return ch


_SK = dict(margin=1.05, direction=(0.8, -1.3, 1.0))
add("modpro.scatter_add", {"where": 'FILL'}, _scat_build(), change=_scat_op("modpro.scatter_add", where='FILL'), **_SK)
for _w, _pred in (('EDGES', lambda e: abs(ecenter(e).y) < 0.2 and abs(e.verts[0].co.y - e.verts[1].co.y) < 1e-3),
                  ('POINTS', lambda f: (int(f.index) % 7) == 0), ('CENTERS', lambda f: f.calc_center_median().x > 0.6)):
    if _w == 'POINTS':
        add("modpro.scatter_add", {"where": _w}, _scat_build(_w, sel=lambda f: f.index % 9 == 0, size=0.3),
            change=_scat_op("modpro.scatter_add", edit=True, where=_w), **_SK)
    else:
        add("modpro.scatter_add", {"where": _w}, _scat_build(_w, sel=(lambda e: abs(ecenter(e).y) < 0.02 and
                                                                     abs(e.verts[0].co.y - e.verts[1].co.y) < 1e-4)
                                                         if _w == 'EDGES' else (lambda f: f.calc_center_median().x > 0.05),
                                                         size=0.3),
            change=_scat_op("modpro.scatter_add", edit=True, where=_w), **_SK)
add("modpro.scatter_add", {"where": 'VGROUP'}, _scat_build(vg=True), change=_scat_op("modpro.scatter_add", where='VGROUP'),
    **_SK)
for _pr in ('ROCKS', 'GRASS', 'DEBRIS', 'BOLTS'):
    add("modpro.scatter_preset", {"preset": _pr}, _scat_build(size=0.3 if _pr == 'BOLTS' else 4.0),
        change=_scat_op("modpro.scatter_preset", preset=_pr), **_SK)
def _use_sel_build():
    o = _ground()
    op("modpro.scatter_preset", preset='ROCKS')
    d = {"o": o, "s": [sphere(0.18, loc=(-2.6, -1.2, 0.2), col=GREEN), cyl(0.12, 0.4, loc=(-2.6, -0.4, 0.2), col=ORANGE)]}
    select(*d["s"], o, active=o)
    return d


add("modpro.scatter_sources", {"action": 'SELECTED'}, _use_sel_build,
    change=_scat_op("modpro.scatter_sources", action='SELECTED'), **_SK)


def _filled():
    o = _ground()
    op("modpro.scatter_add", where='FILL')
    select(o)
    return {"o": o}


_STROKE = json.dumps if False else None


def _stroke(kind, pts):
    import json as _j

    def ch(ctx):
        select(ctx["o"])
        op("modpro.scatter_paint", kind=kind, radius=0.6, stroke=_j.dumps(pts))
    return ch


_PATH_PTS = [[x * 0.25 - 1.8, 0.4 * math.sin(x * 0.4), 0.0] for x in range(15)]
add("modpro.scatter_paint", {"kind": 'ADD'}, lambda: {"o": _ground()}, change=_stroke('ADD', _PATH_PTS), **_SK)
add("modpro.scatter_paint", {"kind": 'ERASE'}, _filled, change=_stroke('ERASE', _PATH_PTS), **_SK)
add("modpro.scatter_paint", {"kind": 'GROW'}, _filled, change=_stroke('GROW', _PATH_PTS), **_SK)
add("modpro.scatter_paint", {"kind": 'SHRINK'}, _filled, change=_stroke('SHRINK', _PATH_PTS), **_SK)


def _avoid_build():
    o = _ground()
    op("modpro.scatter_add", where='FILL')
    house = cube(1, scale=(1.2, 0.8, 0.8), loc=(0.3, 0.2, 0.4), col=ORANGE)
    select(house, o, active=o)
    return {"o": o, "h": house}


add("modpro.scatter_sources", {"action": 'AVOID'}, _avoid_build,
    change=lambda ctx: (select(ctx["h"], ctx["o"], active=ctx["o"]), op("modpro.scatter_sources", action='AVOID')),
    **_SK)


# ============================================================================ Deform

def _tall():
    o = cube(1, scale=(0.6, 0.6, 2.4), loc=(0, 0, 1.2))
    bm = editmode(o)
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1], cuts=12)
    bmesh.update_edit_mesh(o.data)
    objmode()
    select(o)
    return {"o": o}


def _long():
    o = cube(1, scale=(3.0, 0.4, 0.4), loc=(0, 0, 0.2))
    bm = editmode(o)
    bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if abs(e.verts[0].co.x - e.verts[1].co.x) > 1], cuts=16)
    bmesh.update_edit_mesh(o.data)
    objmode()
    select(o)
    return {"o": o}


def _deform(method):
    def b():
        d = _long() if method == 'BEND' else _tall()
        op("modpro.deform", method=method)
        d["m"] = d["o"].modifiers[-1]
        return d

    def anim(ctx, t):
        m = ctx["m"]
        if m.type == 'SIMPLE_DEFORM':
            if method in ('BEND', 'TWIST'):
                m.angle = math.radians(120 if method == 'BEND' else 180) * t
            else:
                m.factor = (-0.9 if method == 'TAPER' else 0.6) * t
    add("modpro.deform", {"method": method}, b, anim=anim, margin=1.25,
        direction=(0.3, -1.0, 1.4) if method == 'BEND' else (1.0, -1.25, 0.4))


for _m in ('BEND', 'TAPER', 'TWIST', 'STRETCH'):
    _deform(_m)


def _lat_build():
    d = _tall()
    op("modpro.lattice")
    lat = next(x for x in C.scene.objects if x.type == 'LATTICE')
    d["lat"] = lat
    d["co"] = [Vector(p.co_deform) for p in lat.data.points]
    return d


def _lat_anim(ctx, t):
    lat = ctx["lat"]
    for p_, c0 in zip(lat.data.points, ctx["co"]):
        k = 1 + 1.6 * t if c0.z > 0.2 else 1
        p_.co_deform = Vector((c0.x * k, c0.y * k, c0.z))
    ctx["o"].update_tag()


add("modpro.lattice", None, _lat_build, anim=_lat_anim, margin=1.3, direction=(1.0, -1.25, 0.4))


def _conform_build():
    s = sphere(1, col=GREY, seg=48, rings=24)
    d = cube(1, loc=(-0.3, 0, 1.5), scale=(0.8, 0.8, 0.05), col=ORANGE)
    select(d, s, active=s)
    op("modpro.conform")
    return {"s": s, "d": d}


add("modpro.conform", None, _conform_build,
    anim=lambda ctx, t: setattr(ctx["d"].location, "x", -0.3 + 0.7 * t), direction=(0.4, -1.4, 0.9), margin=1.4,
    frame=lambda ctx: [ctx["s"]])


def _radial_build():
    o = cyl(0.12, 0.3, loc=(1.0, 0, 0), col=STEEL)
    hub = cyl(1.2, 0.2, loc=(0, 0, -0.2), verts=48, col=GREY)
    select(o)
    return {"o": o}


add("modpro.radial_array", None, _radial_build, change=_obj_op("modpro.radial_array"), margin=1.2,
    direction=(0.6, -1.2, 1.3))


# ============================================================================ Display

def _look_step(ctx):
    op("modpro.look_cycle")



add("modpro.subd_preview", None, _sp_build, change=lambda ctx: (select(ctx["o"]), op("modpro.subd_preview"),
                                                               wire(ctx["o"], (0.85, 0.87, 0.9), 0.01)), margin=1.3)


# ============================================================================ Library

def _place_build():
    s = sphere(1.0, col=GREY, seg=48, rings=24)
    p_ = cyl(0.15, 0.5, loc=(-2.0, -0.5, 0.25), col=ORANGE)
    select(p_)
    return {"s": s, "p": p_}


def _place(ctx):
    """Place / Attach stand the part on the surface under the mouse (its normal): here at three points."""
    p_ = ctx["p"]
    s = ctx["s"]
    hits = []
    for d in (Vector((0.3, -0.5, 0.8)), Vector((-0.5, -0.4, 0.75)), Vector((0.6, 0.2, 0.75))):
        ok, loc, nrm, _i = s.ray_cast(d.normalized() * 3, -d.normalized())
        hits.append((loc, nrm))
    for k, (loc, nrm) in enumerate(hits):
        o = p_ if k == 0 else p_.copy()
        if k:
            C.collection.objects.link(o)
        rot = nrm.to_track_quat('Z', 'Y').to_matrix().to_4x4()
        o.matrix_world = Matrix.Translation(loc + nrm * 0.25) @ rot


add("modpro.place_parts", None, _place_build, change=_place, margin=1.2, direction=(0.6, -1.4, 0.9))


def _attach(ctx):
    p_ = ctx["p"]
    ok, loc, nrm, _i = ctx["s"].ray_cast(Vector((0.6, -1.2, 2.4)), -Vector((0.3, -0.6, 1.2)).normalized())
    rot = nrm.to_track_quat('Z', 'Y').to_matrix().to_4x4()
    p_.matrix_world = Matrix.Translation(loc + nrm * 0.25) @ rot


add("modpro.attach", None, _place_build, change=_attach, margin=1.2, direction=(0.6, -1.4, 0.9))


# ============================================================================ Align

def _three():
    a = cube(1, scale=(0.8, 0.8, 0.8), loc=(-1.6, -0.5, 0.3), col=GREY)
    b = cube(1, scale=(0.6, 1.0, 1.4), loc=(0.2, 0.6, 1.0), col=GREY)
    act = cube(1, scale=(1.2, 1.2, 1.2), loc=(1.8, 0.0, 0.0), col=BLUE)
    select(a, b, act, active=act)
    return {"objs": [a, b, act]}


def _three_world():
    d = _three()
    for o, dl in zip(d["objs"], (Vector((0.6, 1.0, 0.8)), Vector((0.9, 0.4, 1.0)), Vector((0.5, -0.6, 0.9)))):
        o.location += dl
    return d


def _align(**props):
    def ch(ctx):
        select(*ctx["objs"])
        op("modpro.align_axis", **props)
        _guide(ctx, props)
    return ch


def _guide(ctx, props):
    """A line in the axis colour where the parts now line up (the active part's side, or the world's 0)."""
    ax, side = props.get("axis"), props.get("side")
    if ax not in ("X", "Y", "Z") or side not in ("MIN", "CENTER", "MAX"):
        return
    i = "XYZ".index(ax)
    if props.get("target") == 'WORLD':
        v = 0.0
    else:
        lo, hi = bbox([ctx["objs"][-1]])
        v = {"MIN": lo[i], "CENTER": (lo[i] + hi[i]) / 2, "MAX": hi[i]}[side]
    lo, hi = bbox(ctx["objs"])
    j = 1 if ax == 'X' else (0 if ax == 'Y' else 0)
    a, b = Vector((0, 0, 0)), Vector((0, 0, 0))
    a[i] = b[i] = v
    a[j], b[j] = lo[j] - 0.4, hi[j] + 0.4
    k = 3 - i - j
    a[k] = b[k] = (lo[k] if ax != 'Z' else (lo[k] + hi[k]) / 2)
    col = {"X": RED, "Y": GREEN, "Z": (0.2, 0.5, 1.0)}[ax]
    tubes([(a, b)], col, 0.03, "guide")


_AD = {"X": (0.15, -1.4, 0.7), "Y": (1.4, -0.15, 0.7), "Z": (0.9, -1.3, 0.35), "ALL": (1.0, -1.25, 0.85)}
for _ax in "XYZ":
    for _sd in ('MIN', 'CENTER', 'MAX'):
        add("modpro.align_axis", {"axis": _ax, "side": _sd}, _three, change=_align(axis=_ax, side=_sd), margin=1.15,
            direction=(0.1, -0.5, 1.6) if _ax != 'Z' else _AD['Z'], orbit=12)
add("modpro.align_axis", {"axis": 'Z', "side": 'AFTER'}, _three, change=_align(axis='Z', side='AFTER'), margin=1.15,
    direction=_AD['Z'])
for _ax in "XYZ":
    add("modpro.align_axis", {"axis": _ax, "side": 'CENTER', "target": 'WORLD'}, _three_world,
        change=_align(axis=_ax, side='CENTER', target='WORLD'), margin=1.15,
        direction=(0.1, -0.5, 1.6) if _ax != 'Z' else _AD['Z'], orbit=12)
add("modpro.align_axis", {"axis": 'ALL', "side": 'CENTER', "target": 'WORLD'}, _three_world,
    change=_align(axis='ALL', side='CENTER', target='WORLD'), margin=1.15)
add("modpro.align_axis", {"axis": 'ALL', "side": 'CENTER', "target": 'WORLD', "by": 'ORIGIN'}, _three_world,
    change=_align(axis='ALL', side='CENTER', target='WORLD', by='ORIGIN'), margin=1.15)
add("modpro.align_axis", {"axis": 'Z', "side": 'MIN', "target": 'WORLD'}, _three_world,
    change=_align(axis='Z', side='MIN', target='WORLD'), margin=1.15, direction=_AD['Z'])


def _world_axes():
    """A floor and the world axes, so 'the world' has a place in the picture."""
    tubes([(Vector((-3, 0, 0)), Vector((3, 0, 0)))], RED, 0.02, "axX")
    tubes([(Vector((0, -3, 0)), Vector((0, 3, 0)))], GREEN, 0.02, "axY")


def _row():
    objs = []
    for i, x in enumerate((-2.4, -1.9, 0.4, 2.4)):
        objs.append(cube(0.6, loc=(x, 0, 0.3) if True else None, col=BLUE if i == 3 else GREY))
    if True:
        objs[1].location.y = 0.0
    select(*objs)
    return {"objs": objs}


def _row_axis(ax):
    def b():
        d = _row()
        i = "XYZ".index(ax)
        for o, v in zip(d["objs"], (-2.4, -1.9, 0.4, 2.4)):
            loc = Vector((0, 0, 0.3))
            loc[i] = v + (0.3 if ax == 'Z' else 0)
            o.location = loc
        return d
    return b


for _ax in "XYZ":
    add("modpro.distribute", {"axis": _ax}, _row_axis(_ax),
        change=lambda ctx, ax=_ax: (select(*ctx["objs"]), op("modpro.distribute", axis=ax)), margin=1.15,
        direction={"X": (0.25, -1.4, 0.6), "Y": (1.4, -0.25, 0.6), "Z": (1.0, -1.25, 0.3)}[_ax])


def _rot_build():
    a = cube(1, loc=(-1.2, 0, 0.5), col=GREY)
    a.rotation_euler = (0.2, 0.1, 0.6)
    b = cube(1, loc=(0.2, 1.1, 0.5), col=GREY)
    b.rotation_euler = (0, 0.4, -0.3)
    act = cube(1, scale=(1, 1, 1), loc=(1.4, -0.4, 0.5), col=BLUE)
    act.rotation_euler = (0, 0, 0.785)
    select(a, b, act, active=act)
    return {"objs": [a, b, act]}


add("modpro.match_rotation", None, _rot_build,
    change=lambda ctx: (select(*ctx["objs"]), op("modpro.match_rotation")), margin=1.2)


def _f2f_build():
    a = cube(0.8, loc=(-1.6, -0.6, 1.2), col=ORANGE)
    a.rotation_euler = (0.5, 0.3, 0.2)
    t = cube(1.6, loc=(0.6, 0.4, 0.8), col=BLUE)
    select(a, t, active=t)
    return {"a": a, "t": t}


def _f2f(ctx):
    a, t = ctx["a"], ctx["t"]
    select(a, t, active=t)
    fa = min(range(len(a.data.polygons)), key=lambda i: (a.matrix_world.to_3x3() @ a.data.polygons[i].normal).z)
    ft = max(range(len(t.data.polygons)), key=lambda i: t.data.polygons[i].normal.z)
    op("modpro.face_to_face", mover=a.name, mover_face=fa, target=t.name, target_face=ft)


add("modpro.face_to_face", None, _f2f_build, change=_f2f, margin=1.2)


def _bd_build():
    floor = cube(1, scale=(3.0, 2.4, 0.3), loc=(0, 0, -0.15), col=GREY)
    part = cyl(0.45, 0.6, loc=(0, 0, 0.2), col=BLUE)
    select(part)
    return {"o": part, "f": floor}


def _bd(skirt):
    def ch(ctx):
        select(ctx["o"])
        op("modpro.blend_detail", skirt=skirt)
    return ch


def _bd_curved():
    """A boss with a flat bottom on a round tank (on a flat floor nothing would change): before, its base shows
    gaps where the tank curves away; after, the base follows the curve."""
    tank = cyl(1.0, 3.0, loc=(0, 0, -1.0), verts=128, col=GREY, rot=(math.pi / 2, 0, 0))
    for p in tank.data.polygons:
        p.use_smooth = len(p.vertices) == 4
    part = cyl(0.42, 0.55, loc=(0, 0, 0.275), verts=48, col=BLUE)
    bm = bmesh.new()                       # rings up the side: the blend band is the lowest few, the rest stays
    bm.from_mesh(part.data)
    side = [e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 0.3]
    bmesh.ops.subdivide_edges(bm, edges=side, cuts=10, use_grid_fill=False)
    bm.to_mesh(part.data)
    bm.free()
    select(part)
    return {"o": part, "f": tank}


_BD_BOX = ((-0.8, -0.5, -0.3), (0.8, 0.5, 0.65))
add("modpro.blend_detail", {"skirt": False}, _bd_curved, change=_bd(False), box=_BD_BOX, margin=1.05,
    direction=(0.2, -1.3, 0.2), orbit=16)
add("modpro.blend_detail", {"skirt": True}, _bd_curved, change=_bd(True), box=((-0.8, -0.5, -0.3), (0.8, 0.5, 0.85)),
    margin=1.05,
    direction=(0.2, -1.3, 0.2), orbit=16)


def axes(o, size=1.3):
    """The part's own axes (red X, green Y, blue Z) from its origin: what Orient to Face turns."""
    for x in [x for x in C.scene.objects if x.name.startswith("ax_")]:
        bpy.data.objects.remove(x)
    mw = o.matrix_world
    c = mw.translation
    for i, col in enumerate((RED, GREEN, (0.2, 0.5, 1.0))):
        d = (mw.to_3x3().normalized() @ Vector([1 if j == i else 0 for j in range(3)])) * size
        tubes([(c, c + d)], col, 0.035, "ax_" + "xyz"[i])


def _orient_build():
    o = _chamfered_block()
    paint(o, GREY)
    sel_faces(o, lambda f: 0.2 < f.normal.x < 0.95 and f.normal.z > 0.2)
    objmode()
    hilite_selected(o)
    axes(o)
    return {"o": o}


def _orient(ctx):
    o = ctx["o"]
    editmode(o)
    op("modpro.align", action='ORIENT')
    objmode()
    axes(o)


add("modpro.align", {"action": 'ORIENT'}, _orient_build, change=_orient, margin=1.3, direction=(0.9, -1.4, 0.8))


def _tocursor_build():
    o = cube(0.8, loc=(-1.4, -0.6, 0.4))
    C.scene.cursor.location = (1.2, 0.8, 0.4)
    cursor_mark(Vector((1.2, 0.8, 0.4)))
    select(o)
    return {"o": o}


add("modpro.align", {"action": 'TO_CURSOR'}, _tocursor_build,
    change=lambda ctx: (select(ctx["o"]), op("modpro.align", action='TO_CURSOR')), margin=1.2)


def _resetrot_build():
    o = cube(1.0, loc=(0, 0, 0.5))
    o.rotation_euler = (0.5, 0.3, 0.7)
    select(o)
    return {"o": o}


add("modpro.align", {"action": 'RESET_ROT'}, _resetrot_build,
    change=lambda ctx: (select(ctx["o"]), op("modpro.align", action='RESET_ROT')), margin=1.4)


# ---- Pivot drawers: Origin to, 3D cursor to, Mirror X / Y / Z, Spread, Flatten

def _origin_build():
    o = cube(1, scale=(1.2, 0.8, 0.6), loc=(0.6, 0.3, 0.6))
    bpy.ops.object.origin_set(type='ORIGIN_CURSOR')
    C.scene.cursor.location = (-1.2, -0.8, 0.0)
    sel_faces(o, lambda f: f.normal.x > 0.9)
    objmode()
    hilite_selected(o)
    select(o)
    marker(o.matrix_world.translation, ORANGE, 0.09)
    cursor_mark(Vector((-1.2, -0.8, 0.0)))
    tubes([(Vector((-1.8, 0, 0)), Vector((1.8, 0, 0)))], RED, 0.012, "axX")
    tubes([(Vector((0, -1.4, 0)), Vector((0, 1.4, 0)))], GREEN, 0.012, "axY")
    return {"o": o}


def _origin(mode):
    def ch(ctx):
        o = ctx["o"]
        if mode == 'SELECTION':
            editmode(o)
        else:
            select(o)
        op("modpro.origin", mode=mode)
        objmode()
        for x in list(C.scene.objects):
            if x.name == "marker":
                bpy.data.objects.remove(x)
        marker(o.matrix_world.translation, ORANGE, 0.09)
    return ch


for _m in ("CENTER", "BASE", "TOP", "CURSOR", "SELECTION", "WORLD"):
    add("modpro.origin", {"mode": _m}, _origin_build, change=_origin(_m), margin=1.2, direction=(0.7, -1.3, 0.8))


def _cursor(mode):
    def ch(ctx):
        o = ctx["o"]
        if mode == 'SELECTION':
            editmode(o)
        else:
            select(o)
        op("modpro.cursor", mode=mode)
        objmode()
        for x in list(C.scene.objects):
            if x.name.startswith("cursor"):
                bpy.data.objects.remove(x)
        cursor_mark(Vector(C.scene.cursor.location))
    return ch


for _m in ("CENTER", "ORIGIN", "SELECTION", "WORLD"):
    add("modpro.cursor", {"mode": _m}, _origin_build, change=_cursor(_m), margin=1.2, direction=(0.7, -1.3, 0.8))


def _mirror_build():
    o = _lopsided('X', True)
    bm = editmode(o)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.x < -1e-4], context='VERTS')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.y < -1e-4], context='VERTS')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < -1e-4], context='VERTS')
    bmesh.update_edit_mesh(o.data)
    objmode()
    select(o)
    return {"o": o}


for _ax in "XYZ":
    add("modpro.mirror", {"axis": _ax}, _mirror_build,
        change=lambda ctx, ax=_ax: (select(ctx["o"]), op("modpro.mirror", axis=ax)), margin=1.3)


def _spread_build():
    objs = [cube(s_, loc=(x, y, s_ / 2), col=GREY if i < 2 else BLUE)
            for i, (s_, x, y) in enumerate(((0.6, -0.3, 0.4), (0.9, 0.2, -0.2), (0.7, 0.5, 0.5)))]
    select(*objs)
    return {"objs": objs}


def _spread(ax):
    def ch(ctx):
        from modpro import panel as PN
        select(*ctx["objs"])
        PN._arrange_action(C, ("spread_axis", ax))
    return ch


for _ax in "XYZ":
    add("mako.spread", {"axis": _ax}, _spread_build, change=_spread(_ax), margin=1.2,
        direction={"X": (0.3, -1.4, 0.8), "Y": (1.4, -0.3, 0.8), "Z": (1.0, -1.25, 0.4)}[_ax])


def _flat_build():
    o = _bumpy()
    o.rotation_euler = (0.0, 0.0, 0.5)
    sel_faces(o, top)
    objmode()
    hilite_selected(o)
    wire(o)
    return {"o": o}


def _flat(plane):
    def ch(ctx):
        o = ctx["o"]
        editmode(o)
        op("modpro.flatten", plane=plane)
        objmode()
        overlays_clear()
        wire(o)
    return ch


for _pl_ in ("AUTO", "X", "Y", "Z", "LX", "LY", "LZ"):
    add("modpro.flatten", {"plane": _pl_}, _flat_build if _pl_ in ("AUTO", "Z", "LZ") else
        (lambda: (lambda d: (sel_faces(d["o"], lambda f: f.normal.x > 0.9 or f.normal.y > 0.9), objmode(),
                             hilite_selected(d["o"]), d)[-1])({"o": _bumpy_side()})),
        change=_flat(_pl_), margin=1.35, direction=(1.2, -1.0, 0.5))


def _bumpy_side():
    import random
    o = subcube(3)
    rnd = random.Random(5)
    for v in o.data.vertices:
        if v.co.x > 0.99 or v.co.y > 0.99:
            v.co.x += rnd.uniform(-0.3, 0.3) if v.co.x > 0.99 else 0
            v.co.y += rnd.uniform(-0.3, 0.3) if v.co.y > 0.99 else 0
    o.rotation_euler = (0.0, 0.0, 0.5)
    return o


# the clips added for 0.96 and the drawn ones, in this same namespace
_more = os.path.join(os.path.dirname(os.path.abspath(__file__)), "explainers_more.py")
exec(compile(open(_more, encoding="utf-8").read(), _more, "exec"))


# ============================================================================ main

def main():
    args = sys.argv[1:]
    if "--" in args:
        args = args[args.index("--") + 1:]
    if "--list" in args:
        for k in sorted(CLIPS):
            print(k)
        os._exit(0)
    only, shard = [], None
    if "--shard" in args:                    # --shard 2/3: every third clip, from the second (parallel runs)
        i = args.index("--shard")
        a_, n_ = args[i + 1].split("/")
        shard = (int(a_) - 1, int(n_))
        del args[i:i + 2]
    keys = []
    if "--keys" in args:                     # --keys k1 k2: exactly these keys (as --list prints them)
        keys = args[args.index("--keys") + 1:]
        unknown = [k for k in keys if k not in CLIPS]
        if unknown:
            print("unknown keys:", " ".join(unknown), flush=True)
    elif "--only" in args:
        only = args[args.index("--only") + 1:]
    fails = []
    for j, k in enumerate(sorted(CLIPS)):
        if only and not any(w.lower() in k.lower() for w in only):
            continue
        if keys and k not in keys:
            continue
        if shard and j % shard[1] != shard[0]:
            continue
        try:
            CLIPS[k][0]()
        except Exception as e:          # one failing clip must not stop the others
            traceback.print_exc()
            print("FAILED", k, e, flush=True)
            fails.append(k)
    print("done", len(CLIPS), "clips,", len(fails), "failed:", " ".join(fails), flush=True)
    os._exit(1 if fails else 0)


if __name__ == "__main__":
    main()
