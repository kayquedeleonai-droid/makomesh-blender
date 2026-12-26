"""Mako Mesh onboarding demo scene: a model sheet image + a half-modeled prop on top of it.

Run with Blender (Mako Mesh enabled, or not — it falls back to plain Blender objects):

    blender --background --python make_demo_scene.py -- --out ~/Mako-demo.blend
    blender --python make_demo_scene.py                       # opens it in the UI

What you get:
- `Mako Demo Sheet.png` next to the .blend: a clean model sheet of a sci-fi fuel canister (Front, Side, Back in one
  row, Top below Front), drawn with PIL (or numpy when Blender's Python has no PIL). Real size: 0.60 × 0.36 × 1.00 m.
- With Mako: the sheet added with the Sheet Rig (split into its views, scaled to 1 m tall), and a canister body
  half-modeled with History steps (extrude, Smart Inset, extrude in) so a new user can hover / change steps; marked
  "Built on Sheet". The handle and the side vents are left for the user (the sheet shows them).
- Without Mako: four image planes on their axes and the same body as a plain mesh.
"""

import math
import os
import sys

import bpy

W_M, D_M, H_M = 0.60, 0.36, 1.00            # canister size in metres (X, Y, Z)
PX_PER_M = 900                                # sheet resolution
PAD = 90                                      # px around and between views
INK = (34, 38, 46)
LINE = (120, 128, 140)
ACCENT = (61, 123, 255)                       # Mako Electric
PAPER = (246, 247, 249)


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = None
    if "--out" in argv:
        out = os.path.expanduser(argv[argv.index("--out") + 1])
    return out


# ---------------------------------------------------------------------------
# the sheet: simple vector drawing helpers on top of PIL (numpy fallback below)
# ---------------------------------------------------------------------------

def _layout():
    """Pixel boxes of each view (x0, y0, x1, y1), top-left origin, and the image size."""
    w, d, h = (int(v * PX_PER_M) for v in (W_M, D_M, H_M))
    handle = int(0.16 * PX_PER_M)                     # the handle sticks out above the body
    row_h = h + handle
    x = PAD
    boxes = {}
    for name, vw in (("FRONT", w), ("SIDE", d), ("BACK", w)):
        boxes[name] = (x, PAD, x + vw, PAD + row_h)
        x += vw + PAD
    top_y = PAD + row_h + PAD + 40
    boxes["TOP"] = (boxes["FRONT"][0], top_y, boxes["FRONT"][0] + w, top_y + d)
    size = (x, top_y + d + PAD)
    return boxes, size, handle


def draw_sheet_pil(path):
    from PIL import Image, ImageDraw
    boxes, size, handle = _layout()
    img = Image.new("RGB", size, PAPER)
    dr = ImageDraw.Draw(img)
    s = PX_PER_M

    def rrect(b, r, width=5, fill=None, outline=INK):
        dr.rounded_rectangle(b, radius=r, outline=outline, width=width, fill=fill)

    for name, (x0, y0, x1, y1) in boxes.items():
        if name == "TOP":
            rrect((x0, y0, x1, y1), int(0.06 * s), fill=(232, 235, 240))
            cx = (x0 + x1) // 2
            rrect((cx - int(0.17 * s), y0 + int(0.12 * s), cx + int(0.17 * s), y0 + int(0.24 * s)),
                  int(0.04 * s), width=4)                                     # handle seen from above
            dr.ellipse((x1 - int(0.14 * s), y0 + int(0.25 * s), x1 - int(0.06 * s), y0 + int(0.33 * s)),
                       outline=INK, width=4)                                  # filler cap (near the front)
        else:
            by0 = y0 + handle                                                 # body top
            wide = name in ("FRONT", "BACK")
            rrect((x0, by0, x1, y1), int(0.05 * s), fill=(232, 235, 240))
            cx = (x0 + x1) // 2
            hw = int(0.17 * s) if wide else int(0.06 * s)
            rrect((cx - hw, y0 + 10, cx + hw, by0 + 12), int(0.05 * s), width=5)       # handle
            rrect((cx - hw + 28, y0 + 38, cx + hw - 28, by0 - 8), int(0.03 * s), width=3, fill=PAPER)
            # panel lines and bands
            for t in (0.18, 0.82):
                yy = by0 + int(t * (y1 - by0))
                dr.line((x0 + 6, yy, x1 - 6, yy), fill=INK, width=4)
            if name == "FRONT":
                rrect((x0 + int(0.10 * s), by0 + int(0.28 * s), x1 - int(0.10 * s), by0 + int(0.62 * s)),
                      int(0.03 * s), width=4)                                 # front panel (inset)
                for i in range(4):                                            # vents
                    yy = by0 + int((0.34 + 0.07 * i) * s)
                    rrect((x0 + int(0.16 * s), yy, x1 - int(0.16 * s), yy + int(0.035 * s)), 8, width=3,
                          fill=(205, 210, 218))
                dr.ellipse((x1 - int(0.14 * s), by0 + int(0.05 * s), x1 - int(0.06 * s), by0 + int(0.13 * s)),
                           outline=INK, width=4)                              # filler cap
                dr.rectangle((x0 + int(0.06 * s), y1 - int(0.12 * s), x0 + int(0.22 * s), y1 - int(0.08 * s)),
                             fill=ACCENT)                                     # label stripe
            elif name == "BACK":
                for i in range(3):
                    xx = x0 + int((0.14 + 0.16 * i) * s)
                    dr.line((xx, by0 + int(0.24 * s), xx, y1 - int(0.24 * s)), fill=LINE, width=4)
            else:  # SIDE
                rrect((x0 + int(0.06 * s), by0 + int(0.30 * s), x1 - int(0.06 * s), by0 + int(0.60 * s)),
                      int(0.02 * s), width=3)
        # small label under each view (dropped by the detector as a small box)
        dr.text((x0, (y1 if name != "TOP" else y1) + 14), name, fill=LINE)
    # title
    dr.text((PAD, 24), "MAKO DEMO · FUEL CANISTER · 0.60 x 0.36 x 1.00 m", fill=LINE)
    img.save(path)
    return path


def draw_sheet_numpy(path):
    """Fallback (Blender's Python has numpy, not always PIL): the same layout as flat shapes, saved by Blender."""
    import numpy as np
    boxes, (W, H), handle = _layout()
    a = np.ones((H, W, 4), dtype=np.float32)
    a[..., :3] = np.array(PAPER) / 255.0

    def rect(x0, y0, x1, y1, col, t=0):
        sl = (slice(H - y1, H - y0), slice(x0, x1))
        if t:
            a[H - y1:H - y1 + t, x0:x1, :3] = col
            a[H - y0 - t:H - y0, x0:x1, :3] = col
            a[H - y1:H - y0, x0:x0 + t, :3] = col
            a[H - y1:H - y0, x1 - t:x1, :3] = col
        else:
            a[sl][..., :3] = col

    ink = np.array(INK) / 255.0
    fill = np.array((232, 235, 240)) / 255.0
    for name, (x0, y0, x1, y1) in boxes.items():
        by0 = y0 + (handle if name != "TOP" else 0)
        rect(x0, by0, x1, y1, fill)
        rect(x0, by0, x1, y1, ink, 5)
        if name != "TOP":
            cx = (x0 + x1) // 2
            hw = 150 if name in ("FRONT", "BACK") else 54
            rect(cx - hw, y0 + 10, cx + hw, by0 + 12, ink, 5)
    img = bpy.data.images.new("Mako Demo Sheet", W, H, alpha=True)
    img.pixels.foreach_set(a.ravel())
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    return path


def make_sheet(path):
    try:
        return draw_sheet_pil(path)
    except ImportError:
        return draw_sheet_numpy(path)


# ---------------------------------------------------------------------------
# the scene
# ---------------------------------------------------------------------------

def _mako():
    try:
        bpy.ops.modpro.sheet_add.get_rna_type()
        bpy.ops.modpro.step.get_rna_type()
        return True
    except (AttributeError, KeyError):
        return False


def _clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)


def _select_faces(o, pred):
    import bmesh
    bm = bmesh.from_edit_mesh(o.data)
    for f in bm.faces:
        f.select = pred(f)
    bm.select_flush(True)
    bmesh.update_edit_mesh(o.data)


def build_body_mako(ctx):
    bpy.ops.modpro.add(kind='CUBE')
    o = ctx.active_object
    o.name = "Canister Body"
    s = o.modpro
    s.size_x, s.size_y, s.size_z = W_M, D_M, H_M
    s.base_origin = True
    o.location = (0, 0, 0)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_mode(type='FACE')
    top = lambda f: f.normal.z > 0.5
    steps = []
    _select_faces(o, top)
    if bpy.ops.modpro.step(op='INSET') == {'FINISHED'}:
        steps.append(("INSET", dict(thickness=0.03)))
    _select_faces(o, lambda f: f.normal.z > 0.5 and f.calc_area() < W_M * D_M * 0.8)
    if bpy.ops.modpro.step(op='EXTRUDE') == {'FINISHED'}:
        steps.append(("EXTRUDE", dict(amount=0.04)))
    front = lambda f: f.normal.y < -0.5
    _select_faces(o, front)
    if bpy.ops.modpro.step(op='INSET') == {'FINISHED'}:
        steps.append(("INSET", dict(thickness=0.08)))
    bpy.ops.object.mode_set(mode='OBJECT')
    try:                                      # set the steps' values (as if dragged in the balloon) and rebuild
        from modpro import history as H
    except ImportError:
        import importlib
        H = importlib.import_module(o.modpro.__class__.__module__.split(".")[0] + ".history")
    h = H.hist(o)
    H._guard = True
    try:
        for st, (_op, vals) in zip(h.steps, steps):
            for k, v in vals.items():
                setattr(st, k, v)
    finally:
        H._guard = False
    H.replay(o, check_manual=False)
    return o


def build_body_plain(ctx):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, H_M * 0.42))
    o = ctx.active_object
    o.name = "Canister Body"
    o.scale = (W_M, D_M, H_M * 0.84)
    bpy.ops.object.transform_apply(scale=True)
    return o


def plain_sheet_planes(path):
    """Without Mako: one image plane per view, on its axis (Front on XZ, Side on YZ, Top on XY)."""
    img = bpy.data.images.load(path, check_existing=True)
    boxes, (W, H), _handle = _layout()
    mat = bpy.data.materials.new("Mako Demo Sheet")
    mat.use_nodes = True
    nt = mat.node_tree
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.links.new(tex.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
    for name, rot, off in (("FRONT", (math.pi / 2, 0, 0), (0, 0.6, 0)), ("SIDE", (math.pi / 2, 0, math.pi / 2), (-0.6, 0, 0)),
                           ("TOP", (0, 0, 0), (0, 0, -0.01))):
        x0, y0, x1, y1 = boxes[name]
        bpy.ops.mesh.primitive_plane_add(size=1)
        p = bpy.context.active_object
        p.name = f"Sheet {name.title()}"
        p.scale = ((x1 - x0) / PX_PER_M, (y1 - y0) / PX_PER_M, 1)
        p.rotation_euler = rot
        p.location = (off[0], off[1], (y1 - y0) / PX_PER_M / 2 if name != "TOP" else off[2])
        uv = p.data.uv_layers.active.data
        u0, u1 = x0 / W, x1 / W
        v0, v1 = 1 - y1 / H, 1 - y0 / H
        for loop, (u, v) in zip(uv, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
            loop.uv = (u, v)
        p.data.materials.append(mat)
        p.hide_select = True


def main():
    out = _args()
    folder = os.path.dirname(out) if out else (bpy.path.abspath("//") or os.path.expanduser("~"))
    os.makedirs(folder, exist_ok=True)
    sheet_png = os.path.join(folder, "Mako Demo Sheet.png")
    make_sheet(sheet_png)
    _clear()
    ctx = bpy.context
    ctx.scene.cursor.location = (0, 0, 0)
    ctx.scene.unit_settings.system = 'METRIC'
    if _mako():
        bpy.ops.modpro.sheet_add(filepath=sheet_png, open_editor=False)
        base = None
        try:                                   # real size: the front drawing (body + handle) is 1.16 m tall
            from modpro import sheet as S
            sh = S.sheet_of(ctx.scene)
            print("Mako demo: sheet views", [v.view for v in sh.views])
            front = next(v for v in sh.views if v.view == 'FRONT')
            m = S.anchor_matrix(ctx.scene)
            (bl, br, tr, tl), _uv = S.view_quad(sh, front, m)
            S.real_scale(ctx, bl, tl, H_M + 0.16 * (H_M / 1.0))
            (bl, br, tr, tl), _uv = S.view_quad(sh, front, S.anchor_matrix(ctx.scene))
            base = ((bl.x + br.x) / 2, bl.z)
        except Exception as e:
            print("Mako demo: sheet scale", e)
        body = build_body_mako(ctx)
        if base is not None:                   # stand the body on the drawing's feet, centred on it
            body.location.x, body.location.z = base[0], base[1]
        try:
            bpy.ops.object.select_all(action='DESELECT')
            body.select_set(True)
            ctx.view_layer.objects.active = body
            bpy.ops.modpro.sheet_build_on()
        except Exception as e:
            print("Mako demo: built on sheet", e)
    else:
        print("Mako demo: Mako Mesh is not enabled; building a plain scene")
        plain_sheet_planes(sheet_png)
        body = build_body_plain(ctx)
    note = bpy.data.texts.new("READ ME — Mako demo")
    note.write("Mako demo scene\n\n"
               "1. Hover the History steps of 'Canister Body' (panel › History bar) to preview each step.\n"
               "2. Click the Smart Inset step and drag Thickness: the rest rebuilds.\n"
               "3. Model the handle: front view, Quad Draw on the plane, or Create › Cube + Bevel.\n"
               "4. Cut the front vents: Cuts › Instant Cut (R) over the front panel.\n"
               "5. ' hides the sheet in one viewport; Shift+' changes its depth.\n"
               "6. Hold ? for every shortcut. Alt+Space finds any tool.\n")
    if out:
        bpy.ops.wm.save_as_mainfile(filepath=out)
        print("Mako demo saved:", out)
    return body


if __name__ == "__main__":
    main()
