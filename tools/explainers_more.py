"""More tooltip clips for make_explainers.py (run in its namespace, so every helper of it is here).

First the tools that change the model. Then the tools that don't (files, menus, themes): a small drawn picture of what
happens, in the same size and on the same background, so that no button of the panel is left without one."""
from PIL import Image as _I, ImageDraw as _D, ImageFont as _F

TOPV = (0.6, -1.0, 1.4)


def _stamp(o, at, n=(0, 0, 1), size=0.8, pattern='HEX', **kw):
    from modpro import detailstamp as DT, cutsteps as CS
    r = DT.stamp(o, Vector(at), Vector(n), size, pattern=pattern, **kw)
    CS.sync(o)
    return r[0]


def _ghost(c, col=ORANGE, grow=1.001):
    """A solid orange copy of a cutter (cutters draw as wires, Workbench leaves them out)."""
    dg = C.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(c.evaluated_get(dg), depsgraph=dg)
    g = bpy.data.objects.new("ghost", me)
    C.collection.objects.link(g)
    g.matrix_world = c.matrix_world @ Matrix.Scale(grow, 4)
    g["mp_overlay"] = 1
    return paint(g, col)


def _off(name="ghost"):
    for g in [x for x in C.scene.objects if x.name.startswith(name)]:
        g.hide_set(True)
        g.hide_render = True


def _ring(n=1, loc=(0, 0, 0)):
    """A block with a live round cut."""
    from modpro import hs_tools as HS, cutsteps as CS
    o = cube(2, loc=loc)
    c = cyl(0.5, 1.0, loc=(loc[0], loc[1], loc[2] + 1.0), verts=40)
    select(c, o, active=o)
    op("modpro.selected_to_cutters")
    CS.sync(o)
    c.hide_set(True)
    select(o)
    return {"o": o, "c": c}


# ---------------------------------------------------------------------------- Create › Functional parts
def _asset(kind):
    def b():
        before = set(C.scene.objects)
        op("modpro.asset", kind=kind)
        new = [x for x in C.scene.objects if x not in before]
        for i, x in enumerate(new):
            paint(x, BLUE if i == 0 else STEEL)
        return new
    return b


for _k in "HINGE LATCH HANDLE PISTON CAP WHEEL SEAT STICK CONSOLE LIGHT GRILLE".split():
    add("modpro.asset", {"kind": _k}, _asset(_k), anim=lambda c, t: None, orbit=120, margin=1.15,
        direction=(0.7, -1.2, 0.75))


# ---------------------------------------------------------------------------- Cuts
def _cutters_shown():
    d = _ring()
    _ghost(d["c"])
    return d


def _two_shown():
    a, b = _ring(loc=(-1.5, 0, 0)), _ring(loc=(1.5, 0, 0))
    _ghost(a["c"]), _ghost(b["c"])
    return a


def _blink(ctx, t):
    for g in C.scene.objects:
        if g.name.startswith("ghost"):
            g.hide_render = 0.35 < t < 0.97
            g.hide_set(g.hide_render)


add("modpro.toggle_cutters", {"everything": False}, _cutters_shown, change=lambda c: _off(), margin=1.3, direction=TOPV)
add("modpro.toggle_cutters", {"everything": True}, _two_shown, change=lambda c: _off(), margin=1.15, direction=TOPV)


def _edit_hidden():
    d = _ring()
    m = next(x for x in d["o"].modifiers if x.type in {'BOOLEAN', 'NODES'})
    m.show_viewport = m.show_render = False
    d["m"] = m
    wire(d["o"], r=0.014)
    for v in d["o"].data.vertices:
        marker(d["o"].matrix_world @ v.co, r=0.05)
    return d


def _edit_shown(d):
    d["m"].show_viewport = d["m"].show_render = True


add("modpro.cuts_in_edit", None, _edit_hidden, change=_edit_shown, margin=1.3, direction=TOPV)


def _into_mesh(d):
    overlays_clear()
    select(d["o"])
    op("modpro.cuts_into_mesh")
    wire(d["o"], r=0.014)


def _mesh_before():
    d = _ring()
    _ghost(d["c"]).scale *= 1.0
    return d


add("modpro.cuts_into_mesh", None, _mesh_before, change=_into_mesh, margin=1.3, direction=TOPV)


def _applied(d):
    overlays_clear()
    select(d["o"])
    op("modpro.apply_cutters")
    wire(d["o"], r=0.014)


add("modpro.apply_cutters", None, _mesh_before, change=_applied, margin=1.3, direction=TOPV)


def _rounded(d):
    select(d["o"])
    op("modpro.round_cut", width=0.16, segments=8)


add("modpro.round_cut", None, _ring, change=_rounded, box=((-0.8, -0.8, 0.6), (0.8, 0.8, 1.05)), margin=1.1, direction=TOPV)


def _adjust_build():
    b, a = _shape('RECT', 'MESH', action='CUT', w=1.0, h=0.7)
    d = b()
    d["run"] = a
    return d


def _adjust(d, t):
    sh = d["o"].modpro_shape
    sh.depth = 0.03 + 0.06 * t
    sh.width, sh.height = 0.7 + 1.2 * t, 0.5 + 0.9 * t
    sh.corner = 0.22 * t


add("modpro.draw_cutter_adjust", None, _adjust_build, anim=_adjust, margin=1.1, direction=(0.5, -1.0, 1.5))


# the two that clean a cut: thick lines and close to it, or there is nothing to see at this size
CLIPS.pop("modpro_toggle_cutters", None)
_NEAR = ((-1.0, -1.0, 0.55), (1.0, 1.0, 1.0))


def _thick():
    d = _wired_cut()
    overlays_clear()
    bm = bmesh.new()
    bm.from_mesh(d["o"].data)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if f.normal.z > 0.9])
    bm.to_mesh(d["o"].data)
    bm.free()
    wire(d["o"])
    for x in C.scene.objects:
        for m in x.modifiers:
            if m.type == 'WIREFRAME':
                m.thickness = 0.03
    return d


def _thick_after(idname):
    f = _after_wire(idname)

    def ch(d):
        f(d)
        for x in C.scene.objects:
            for m in x.modifiers:
                if m.type == 'WIREFRAME':
                    m.thickness = 0.03
    return ch


add("modpro.boolean_cleanup", None, _thick, change=_thick_after("modpro.boolean_cleanup"), box=_NEAR, margin=1.0, direction=(0.5, -1.0, 1.7), orbit=12)
add("modpro.clean_bevel", None, lambda: {"o": _cut_part()["o"]}, change=_obj_op("modpro.clean_bevel", width=0.09), box=_NEAR, margin=1.0,
    direction=(0.5, -1.0, 1.7), orbit=12)


# ---------------------------------------------------------------------------- Hard S
def _slab(x=2.6, y=1.8, h=0.4, col=BLUE):
    o = cube(1, scale=(x, y, h), loc=(0, 0, -h / 2), col=col)
    select(o)
    return {"o": o}


def _top_picked(d):
    o = d["o"]
    for p in o.data.polygons:
        p.select = p.normal.z > 0.9
    for e in o.data.edges:
        e.select = False
    hilite_selected(o)
    return d


def _plated(d):
    o = d["o"]
    paint(o, BLUE)
    for p in o.data.polygons:
        p.material_index = 0
    select(o)
    op("modpro.plating", rows=3, cols=5, gap=0.03, depth=0.035, bolt=0.045, space=0.26, margin=0.05, seed=5, hatch=0.15, vent=0.15)
    for x in C.scene.objects:
        if x.get("mako_bolts_of"):
            paint(x, STEEL)


add("modpro.plating", None, lambda: _top_picked(_slab()), change=_plated, margin=1.05, direction=(0.5, -1.0, 1.5))


def _autop(d):
    o = d["o"]
    paint(o, BLUE)
    for p in o.data.polygons:
        p.material_index = 0
    sel_faces(o, top)
    op("modpro.auto_panels", joint=0.02, count=8, screws=0.5)


add("modpro.auto_panels", None, lambda: _top_picked(_slab()), change=_autop, margin=1.05, direction=(0.5, -1.0, 1.5))


def _kit(d):
    overlays_clear()
    sel_edges(d["o"], lambda e: all(v.co.z > -0.01 for v in e.verts))
    op("modpro.edge_kit", size=0.17, spacing=2.4)


def _kit_build():
    d = _slab()
    edge_lines(d["o"], lambda e, me: all(me.vertices[i].co.z > -0.01 for i in e.vertices), ORANGE, r=0.02)
    return d


add("modpro.edge_kit", None, _kit_build, change=_kit, margin=1.05, direction=(0.5, -1.0, 1.5))


def _filled(d):
    o = d["o"]
    paint(o, BLUE)
    for p in o.data.polygons:
        p.material_index = 0
    sel_faces(o, top)
    op("modpro.pattern_fill", pattern='HEX', across=6, mode='RECESS')


add("modpro.pattern_fill", None, lambda: _top_picked(_slab()), change=_filled, margin=1.05, direction=(0.5, -1.0, 1.5))

add("modpro.stencil_library", None, _slab, margin=1.05, direction=(0.5, -1.0, 1.5), steps=(
    (2, lambda d: _stamp(d["o"], (-0.75, 0.1, 0), size=0.85, pattern='HEX')),
    (5, lambda d: _stamp(d["o"], (0.25, 0.3, 0), size=0.8, pattern='CROSS' if _has('CROSS') else 'DOT')),
    (8, lambda d: _stamp(d["o"], (0.8, -0.45, 0), size=0.6, pattern='DOT'))))


def _has(k):
    from modpro import patternfill as PF
    return k in PF.CATALOG


_ELL = [(-0.9, -0.5), (0.1, -0.5), (0.1, 0.0), (-0.4, 0.0), (-0.4, 0.5), (-0.9, 0.5)]
_ELL2 = _ELL[:2] + [(0.1, 0.0), (0.6, 0.0), (0.6, 0.5), (-0.9, 0.5)]


def _gridlines(x=1.2, y=0.8, s=0.1, pts=None):
    seg = []
    n, m = int(2 * x / s + 0.5), int(2 * y / s + 0.5)
    for i in range(0, n + 1, 1):
        seg.append((Vector((-x + i * s, -y, 0.006)), Vector((-x + i * s, y, 0.006))))
    for j in range(0, m + 1, 1):
        seg.append((Vector((-x, -y + j * s, 0.006)), Vector((x, -y + j * s, 0.006))))
    tubes(seg, (0.14, 0.26, 0.5), r=0.006, name="gridlines")
    if pts:
        _flatpoly(pts)


def _flatpoly(pts, col=ORANGE, z=0.012):
    me = bpy.data.meshes.new("fill")
    me.from_pydata([(a, b, z) for a, b in pts], [], [tuple(range(len(pts)))])
    g = bpy.data.objects.new("fill", me)
    C.collection.objects.link(g)
    g["mp_overlay"] = 1
    return paint(g, col)


def _cutpoly(d, pts, depth=0.14):
    from modpro import shape as SH
    overlays_clear()
    for x in [x for x in C.scene.objects if x.parent is d["o"]]:
        bpy.data.objects.remove(x)
    for m in list(d["o"].modifiers):
        d["o"].modifiers.remove(m)
    SH.make_shape(C, Matrix.Identity(4), 'POLY', pts2d=pts, depth=depth, action='CUT', target=d["o"])


def _fg_build():
    d = _slab()
    _gridlines()
    return d


add("modpro.face_grid", None, _fg_build, margin=1.05, direction=(0.35, -1.0, 1.7), orbit=14, steps=(
    (2, lambda d: _flatpoly(_ELL[:1] + [(-0.4, -0.5), (-0.4, 0.5), (-0.9, 0.5)])), (4, lambda d: _flatpoly(_ELL)),
    (7, lambda d: _cutpoly(d, _ELL))))


def _fge_build():
    d = _slab()
    _cutpoly(d, _ELL)
    return d


add("modpro.face_grid", {"edit": True}, _fge_build, margin=1.05, direction=(0.35, -1.0, 1.7), orbit=14, steps=(
    (2, lambda d: _gridlines(pts=_ELL)), (5, lambda d: _flatpoly(_ELL2, z=0.02)), (8, lambda d: _cutpoly(d, _ELL2))))


def _saved(d):
    for i, (x, y) in enumerate(((0.45, 0.4), (0.95, 0.4), (0.45, -0.35), (0.95, -0.35))):
        from modpro import shape as SH
        SH.make_shape(C, Matrix.Translation((x + 0.1, y, 0)), 'POLY', pts2d=[(a * 0.42, b * 0.5) for a, b in _ELL], depth=0.1, action='CUT', target=d["o"])


def _save_build():
    from modpro import shape as SH
    d = _slab()
    SH.make_shape(C, Matrix.Translation((-0.25, 0, 0)), 'POLY', pts2d=[(a * 1.0, b * 1.1) for a, b in _ELL], depth=0.14, action='CUT', target=d["o"])
    return d


add("modpro.save_stencil", None, _save_build, margin=1.05, direction=(0.35, -1.0, 1.7), orbit=14, steps=(
    (2, lambda d: _flatpoly([(a - 0.25, b * 1.1) for a, b in _ELL])), (5, lambda d: (overlays_clear(), _saved(d)))))

_LN = [(-1.3, -0.35), (-0.2, -0.35), (0.3, 0.35), (1.3, 0.35)]
_LN2 = [(-1.3, -0.35), (0.2, -0.35), (0.5, 0.05), (1.3, 0.05)]


def _clicks(pts, line=True):
    w = [Vector((a, b, 0.012)) for a, b in pts]
    if line:
        tubes(list(zip(w[:-1], w[1:])), ORANGE, r=0.014, name="clicks")
    for p in w[1:-1]:
        marker(p, r=0.055)


def _line(pts, closed=False, clear=True, **kw):
    def ch(d):
        from modpro import panellines as PL
        if clear:
            overlays_clear()
        c = PL.make_panel_line(C, d["o"], [Vector((a, b, 0)) for a, b in pts], closed=closed, **kw)
        c.hide_render = True
        c.hide_set(True)
        w = [Vector((a, b, 0.001)) for a, b in pts]
        tubes(list(zip(w[:-1], w[1:])) + ([(w[-1], w[0])] if closed else []), DARK, r=kw.get("width", 0.05) * 0.32, name="groove")
    return ch


def _line_build():
    d = _slab()
    _clicks(_LN)
    return d


add("modpro.panel_line_draw", None, _line_build, change=_line(_LN, width=0.055, depth=0.05), margin=1.05, direction=(0.5, -1.0, 1.5))


def _seam_build2():
    d = _slab()
    w = [Vector((a, b, 0.012)) for a, b in _LN]
    tubes(list(zip(w[:-1], w[1:])), ORANGE, r=0.014, name="clicks")
    return d


add("modpro.panel_line_draw", {"seam": True}, _seam_build2, change=_line(_LN, width=0.022, depth=0.05), margin=1.05,
    direction=(0.5, -1.0, 1.5))


def _edit_line_build():
    d = _slab()
    _line(_LN, width=0.055, depth=0.05)(d)
    return d


def _reline(d):
    for x in [x for x in C.scene.objects if x.parent is d["o"]]:
        bpy.data.objects.remove(x)
    for m in list(d["o"].modifiers):
        d["o"].modifiers.remove(m)
    _line(_LN2, width=0.055, depth=0.05)(d)
    _clicks(_LN2, line=False)


add("modpro.panel_line_draw", {"edit": True}, _edit_line_build, margin=1.05, direction=(0.5, -1.0, 1.5), steps=(
    (2, lambda d: _clicks(_LN, line=False)), (5, _reline)))


def _from_curve_build():
    d = _slab()
    d["c"] = poly_curve([(a, b, 0.0) for a, b in _LN], name="Line")
    show_curve(d["c"], 0.02)
    return d


def _from_curve(d):
    d["c"].hide_render = True
    d["c"].hide_set(True)
    _line(_LN, width=0.055, depth=0.05)(d)


add("modpro.panel_line_from_curve", None, _from_curve_build, change=_from_curve, margin=1.05, direction=(0.5, -1.0, 1.5))


def _tone(kind):
    def ch(d):
        o = d["o"]
        o.data.materials.clear()
        for p in o.data.polygons:
            p.material_index = 0
        paint(o, BLUE)
        sel_faces(o, lambda f: f.normal.z > 0.9 and abs(f.calc_center_median().x) < 0.5)
        op("modpro.tone", kind=kind)
        objmode()
        for m in o.data.materials:
            if m and not m.name.startswith("c0"):
                b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None) if m.node_tree else None
                if b is not None:
                    m.diffuse_color = b.inputs["Base Color"].default_value
    return ch


def _tone_build():
    d = _slab()
    o = d["o"]
    bm = bmesh.new()
    bm.from_mesh(o.data)
    for x in (-0.5, 0.5):
        bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=(x, 0, 0), plane_no=(1, 0, 0))
    bm.to_mesh(o.data)
    bm.free()
    for p in o.data.polygons:
        p.select = p.normal.z > 0.9 and abs(p.center.x) < 0.5
    hilite_selected(o)
    return d


for _k in ('LIGHT', 'MID', 'DARK'):
    add("modpro.tone", {"kind": _k}, _tone_build, change=_tone(_k), margin=1.05, direction=(0.5, -1.0, 1.5))


def _hinge_build():
    fr = cube(1, scale=(2.4, 0.2, 2.0), col=GREY)
    door = cube(1, scale=(1.3, 0.1, 1.5), loc=(0.0, -0.16, 0))
    pin = cyl(0.06, 1.6, loc=(-0.65, -0.24, 0), col=STEEL)
    select(door, pin, active=pin)
    op("modpro.hinge", low=0.0, high=math.radians(-115))
    from modpro import hinge as HG
    return {"h": HG.of(door)}


def _swing(d, t):
    d["h"].modpro_hinge.open = t
    d["h"].update_tag()


add("modpro.hinge", None, _hinge_build, anim=_swing, margin=1.05, direction=(0.5, -1.4, 0.7), orbit=14)


def _radial_build():
    hub = cyl(0.45, 0.5, verts=48, col=GREY)
    b = cube(1, scale=(0.9, 0.16, 0.3), loc=(0.95, 0, 0))
    select(b)
    return {"b": b, "hub": hub}


def _radial(d, t):
    b = d["b"]
    n = 1 + int(round(t * 11))
    if n > 1 and not d.get("on"):
        bpy.ops.modpro.radial_around('EXEC_DEFAULT', center=d["hub"].name, copies=n)
        d["on"] = 1
    if d.get("on"):
        b.modpro_ring.copies = max(n, 1)


add("modpro.radial_around", None, _radial_build, anim=_radial, margin=1.05, direction=(0.5, -1.0, 1.3), orbit=10)


def _bakef_build():
    a = cube(1.6, col=BLUE)
    b = cyl(0.45, 1.4, loc=(0, 0, 1.1), verts=48, col=ORANGE)
    select(a, b, active=a)
    return {"a": a, "b": b}


def _bakef(d):
    select(d["a"], d["b"], active=d["a"])
    op("modpro.bake_final", contact=0.22)
    o = C.active_object
    paint(o, BLUE)
    for p in o.data.polygons:
        p.material_index = 0
    for x in (d["a"], d["b"]):
        x.hide_render = True
        x.hide_set(True)


add("modpro.bake_final", None, _bakef_build, change=_bakef, margin=1.15)


def _grip_build():
    d = {"o": cyl(0.6, 1.8, verts=96, rot=(0, math.radians(90), 0), col=STEEL)}
    for p in d["o"].data.polygons:
        p.use_smooth = len(p.vertices) < 5
    sc = C.scene
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = 12
    sc.cycles.use_denoising = True
    sc.view_settings.view_transform = 'Standard'
    w = sc.world or bpy.data.worlds.new("w")
    sc.world = w
    w.use_nodes = True
    next(n for n in w.node_tree.nodes if n.type == 'BACKGROUND').inputs[0].default_value = (0.047, 0.05, 0.056, 1)
    for loc, e, s in (((-2, -3, 4), 260, 1.5), ((4, -2, 1), 90, 1)):
        l_ = bpy.data.lights.new("l", 'AREA')
        l_.energy, l_.size = e, s
        lo = bpy.data.objects.new("l", l_)
        C.collection.objects.link(lo)
        lo.location = loc
        lo.rotation_euler = (-Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    m = bpy.data.materials.new("grip")
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    b.inputs["Base Color"].default_value = (0.13, 0.27, 0.6, 1)
    b.inputs["Roughness"].default_value = 0.35
    d["o"].data.materials.clear()
    d["o"].data.materials.append(m)
    select(d["o"])
    return d


add("modpro.surface_grip", None, _grip_build, change=lambda d: (select(d["o"]), op("modpro.surface_grip", kind='KNURL', size=0.16, depth=1.2)),
    margin=1.05, direction=(0.5, -1.3, 0.7), orbit=14)


def _cset_build():
    o = subcube(0)
    o.modifiers.new("s", 'SUBSURF').levels = 3
    a = o.data.attributes.new("crease_edge", 'FLOAT', 'EDGE')
    for e in o.data.edges:
        if all(o.data.vertices[v].co.z > 0.9 for v in e.vertices):
            a.data[e.index].value = 1.0
    for p in o.data.polygons:
        p.use_smooth = True
    C.view_layer.update()
    from mathutils.geometry import convex_hull_2d
    me = o.evaluated_get(C.evaluated_depsgraph_get()).to_mesh()
    zt = max(v.co.z for v in me.vertices)
    P_ = [v.co.copy() for v in me.vertices if v.co.z > zt - 1e-3]
    L_ = [P_[i] for i in convex_hull_2d([(v.x, v.y) for v in P_])]
    tubes(list(zip(L_, L_[1:] + L_[:1])), MAGENTA, r=0.035)
    return {"o": o}


def _cset(d):
    overlays_clear()
    for x in d["o"].data.attributes["crease_edge"].data:
        x.value = 0.0


add("modpro.crease_set_edit", {"action": 'DELETE'}, _cset_build, change=_cset, margin=1.15)


def _hipoly(loc):
    d = {"o": cube(1, scale=(1.3, 1.0, 0.24), loc=loc, col=ORANGE)}
    z = loc[2] + 0.12
    for x in (-0.45, 0.45):
        for y in (-0.33, 0.33):
            _bolt = cyl(0.09, 0.08, loc=(loc[0] + x, loc[1] + y, z + 0.04), verts=6, col=ORANGE)
    cyl(0.24, 0.12, loc=(loc[0], loc[1], z + 0.05), verts=40, col=ORANGE)
    return d


def _bake_build(live=False):
    _hipoly((0, 0, 0.75))
    lo = cube(1, scale=(1.3, 1.0, 0.24), loc=(0, 0, -0.35), col=BLUE)
    wire(lo, r=0.012)
    return {"lo": lo}


def _baked(d):
    lo, z = d["lo"], -0.35 + 0.12
    for x in (-0.45, 0.45):
        for y in (-0.33, 0.33):
            cyl(0.09, 0.012, loc=(x, y, z + 0.006), verts=6, col=(0.36, 0.6, 1.0))
    cyl(0.24, 0.012, loc=(0, 0, z + 0.006), verts=40, col=(0.36, 0.6, 1.0))


add("modpro.bake", None, _bake_build, change=_baked, margin=1.1, direction=(0.6, -1.2, 0.9), orbit=14)


def _live_ball(r=1.0, col=GREY):
    s = sphere(r, seg=64, rings=32, col=col)
    for p in s.data.polygons:
        p.use_smooth = True
    return s


def _strip(n, r=1.03, wid=0.24):
    """n quads laid over the ball."""
    me = bpy.data.meshes.new("strip")
    V_, F_ = [], []
    for i in range(n + 1):
        a = -0.75 + i * 0.3
        for s in (-1, 0, 1):
            b = s * wid
            V_.append(Matrix.Rotation(math.radians(42), 3, 'X') @ Vector((math.sin(a) * math.cos(b), math.sin(b), math.cos(a) * math.cos(b))) * r)
    for i in range(n):
        for s in (0, 1):
            k = i * 3 + s
            F_.append((k, k + 1, k + 4, k + 3))
    me.from_pydata(V_, [], F_)
    o = bpy.data.objects.new("strip", me)
    C.collection.objects.link(o)
    paint(o, BLUE)
    for x in me.polygons:
        x.use_smooth = True
    w = wire(o, r=0.016)
    return o, w


def _restrip(d, n):
    for o in d.get("s", ()):
        bpy.data.objects.remove(o)
    d["s"] = _strip(n)


def _blive_build():
    d = {"b": _live_ball(col=ORANGE)}
    for i in range(7):
        a = i * math.tau / 7
        sphere(0.13, loc=(0.55 * math.cos(a), -0.68, 0.45 + 0.5 * math.sin(a) * 0.8), col=ORANGE)
    lo = sphere(1.0, loc=(2.5, 0, 0), seg=12, rings=8)
    wire(lo, r=0.012)
    return d


def _blive(d):
    for i in range(7):
        a = i * math.tau / 7
        sphere(0.13, loc=(2.5 + 0.55 * math.cos(a), -0.60, 0.42 + 0.5 * math.sin(a) * 0.8), col=(0.36, 0.6, 1.0))


add("modpro.bake_from_live", None, _blive_build, change=_blive, margin=1.05, direction=(0.0, -1.4, 0.45), orbit=10)


# ---------------------------------------------------------------------------- Edit, Create, Scatter, Measure, Retopo
def _messy():
    o = subcube(2)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    bad = [f for f in bm.faces if f.normal.z > 0.9][::2] + [f for f in bm.faces if f.normal.y < -0.9][1::3]
    idx = [f.index for f in bad]
    bm.to_mesh(o.data)
    bm.free()
    paint(o, BLUE)
    paint(o, (0.03, 0.03, 0.035), slot=1)
    for i in idx:
        o.data.polygons[i].material_index = 1
    wire(o, r=0.012)
    return {"o": o}


def _cleaned(d):
    for p in d["o"].data.polygons:
        p.material_index = 0


add("modpro.cleanup", None, _messy, change=_cleaned, margin=1.25)


def _enter(d):
    wire(d["o"], r=0.014)
    for v in d["o"].data.vertices:
        marker(d["o"].matrix_world @ v.co, r=0.04)


add("modpro.edit_mesh", None, lambda: {"o": subcube(1)}, change=_enter, margin=1.25)


def _soft_build():
    o = grid(24, 24, 2.4)
    for p in o.data.polygons:
        p.use_smooth = True
    m = marker((0, 0, 0.0), r=0.07)
    return {"o": o, "co": [v.co.copy() for v in o.data.vertices], "m": m}


def _soft(d, t):
    for v, c in zip(d["o"].data.vertices, d["co"]):
        r = min(math.hypot(c.x, c.y) / 0.95, 1)
        v.co.z = 0.9 * t * (1 - r * r) ** 2
    d["o"].data.update()
    d["m"].location.z = 0.9 * t


add("modpro.soft_select", None, _soft_build, anim=_soft, margin=1.05, direction=(0.7, -1.2, 0.8), orbit=14)


def _stick_build():
    return {"b": _live_ball()}


def _stick(d):
    paint(d["b"], GREEN)


add("modpro.make_live", None, _stick_build, margin=1.15, direction=(0.2, -1.3, 0.8), orbit=14, steps=(
    (2, lambda d: paint(d["b"], (0.3, 0.62, 0.3))), (4, lambda d: _restrip(d, 1)), (6, lambda d: _restrip(d, 2)), (8, lambda d: _restrip(d, 4)),
    (10, lambda d: _restrip(d, 5))))


def _lt_build():
    d = {"b": _live_ball(col=(0.3, 0.62, 0.3))}
    d["q"] = cube(1, scale=(0.75, 0.75, 0.06), loc=(0, 0, 0))
    return d


def _lt(d, t):
    a = -0.9 + 1.7 * t
    n = Matrix.Rotation(math.radians(38), 3, 'X') @ Vector((math.sin(a), 0, math.cos(a)))
    d["q"].location = n * 1.03
    d["q"].rotation_euler = n.to_track_quat('Z', 'Y').to_euler()


add("modpro.live_all_tools", None, _lt_build, anim=_lt, margin=1.1, direction=(0.2, -1.3, 0.8), orbit=10)


def _sdfap_build():
    a, s = _sdf_scene()
    op("modpro.sdf_blend")
    from modpro import sdf as SD
    h = C.active_object
    SD.set_input(SD.sdf_mod(h), "Blend", 0.4)
    _sdf_show(h)
    for x in (a, s):
        wire_eval(x, ORANGE, r=0.012)
    return {"h": h}


add("modpro.sdf_apply", None, _sdfap_build, change=lambda d: overlays_clear(), direction=(0.9, -1.4, 0.8), margin=1.2)


def _rocks():
    import random
    rnd = random.Random(4)
    g = grid(10, 10, 2.6, col=BLUE)
    R = []
    for i in range(9):
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=rnd.uniform(0.13, 0.22), location=(-0.9 + (i % 3) * 0.9, -0.9 + (i // 3) * 0.9, 0.06))
        o = C.active_object
        for v in o.data.vertices:
            v.co *= rnd.uniform(0.8, 1.15)
        R.append(paint(o, GREY))
    return {"g": g, "r": R}


def _lift(d, t):
    r = d["r"][4]
    paint(r, ORANGE if t > 0.05 else GREY)
    r.location = (1.0 * t, 0.25 * t, 0.06 + 0.7 * t)


add("modpro.scatter_realize", {"mode": 'OBJECTS'}, _rocks, anim=_lift, margin=1.05, direction=(0.6, -1.1, 1.0), orbit=12)


def _onemesh(d):
    for r in d["r"]:
        paint(r, ORANGE)
        wire(r, r=0.008)


add("modpro.scatter_realize", {"mode": 'MESH'}, _rocks, change=_onemesh, margin=1.05, direction=(0.6, -1.1, 1.0), orbit=12)


def _ruler_build():
    o = cube(1, scale=(2.2, 1.0, 0.9))
    return {"o": o, "a": Vector((-1.1, -0.5, 0.62)), "b": Vector((1.1, -0.5, 0.62))}


def _ruler(d, t):
    overlays_clear()
    b = d["a"].lerp(d["b"], max(t, 0.02))
    tubes([(d["a"], b)], ORANGE, r=0.022)
    for p in (d["a"], b):
        tubes([(p - Vector((0, 0, 0.14)), p + Vector((0, 0, 0.14)))], ORANGE, r=0.022)


add("modpro.ruler", None, _ruler_build, anim=_ruler, margin=1.35, direction=(0.25, -1.4, 0.55), orbit=6)


def _scale_build():
    a = cube(1, loc=(-0.9, 0, 0))
    b = cube(1, loc=(0.9, 0, 0))
    b.scale = (0.9, 0.9, 1.7)
    return {"b": b}


add("modpro.scale_check", None, _scale_build, change=lambda d: paint(d["b"], RED), margin=1.15, direction=(0.35, -1.4, 0.7), orbit=12)


def _bad_build():
    o = subcube(3)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    F_ = [f for f in bm.faces if f.normal.z > 0.9]
    bmesh.ops.triangulate(bm, faces=[F_[5]])
    fr = [f for f in bm.faces if f.normal.y < -0.9]
    e = next(e for e in fr[5].edges if sum(f.normal.y < -0.9 for f in e.link_faces) == 2)
    bmesh.ops.dissolve_edges(bm, edges=[e])
    bm.to_mesh(o.data)
    bm.free()
    paint(o, BLUE)
    wire(o, r=0.012)
    return {"o": o}


def _mark_bad(d):
    o = d["o"]
    paint(o, RED, slot=1)
    for p in o.data.polygons:
        p.material_index = int(len(p.vertices) != 4)


for _n in ("modpro.check_mesh", "modpro.qc_run"):
    add(_n, None, _bad_build, change=_mark_bad, margin=1.25, orbit=16)


def _poles(d):
    o = d["o"]
    n = {}
    for e in o.data.edges:
        for v in e.vertices:
            n[v] = n.get(v, 0) + 1
    for i, k in n.items():
        v = o.data.vertices[i].co
        inner = sum(abs(abs(c) - 1) < 1e-4 for c in v) == 1
        if inner and k != 4:
            marker(o.matrix_world @ v, RED, r=0.075)
    _mark_bad(d)
    paint(o, ORANGE, slot=1)


for _n in ("modpro.topo_guide", "modpro.topo_guide_report"):
    add(_n, None, _bad_build, change=_poles, margin=1.25, orbit=16)


def _lock_build():
    o = subcube(3)
    d = {"o": o, "w": wire(o, r=0.012)}
    return d


add("modpro.topo_lock", None, _lock_build, change=lambda d: paint(d["w"], ORANGE), margin=1.25, orbit=16)


def _look_build():
    a = _cut_part()["o"]
    op("modpro.round_cut", width=0.1) if False else None
    m = a.modifiers.new("b", 'BEVEL')
    m.width, m.segments = 0.08, 4
    for p in a.data.polygons:
        p.use_smooth = True
    return {"o": a}


def _matcap(name):
    def f(d):
        sh = C.scene.display.shading
        sh.light = 'MATCAP'
        sh.studio_light = name
        sh.color_type = 'SINGLE'
        sh.single_color = (0.8, 0.8, 0.8)
    return f


add("modpro.look_cycle", None, _look_build, margin=1.25, steps=(
    (2, _matcap('clay_studio.exr')), (5, _matcap('metal_carpaint.exr')), (8, _matcap('basic_grey.exr'))))


# ============================================================================ drawn clips
_S = 3
_FD = os.path.join("/usr/share/fonts/opentype/inter", "Inter-SemiBold.otf")
BGC, CARD, CARD2, LINE_, TXT, MUT, ACC, BLU = "#3b3c40", "#1f2022", "#2b2d30", "#45484d", "#eceef0", "#8f959b", "#ffb020", "#5b93d6"


class Pen:
    """A 240 × 150 picture, drawn at three times the size."""
    def __init__(self, base=None):
        self.im = (base.resize((W * _S, H * _S), _I.LANCZOS) if base is not None else _I.new("RGB", (W * _S, H * _S), BGC))
        self.d = _D.Draw(self.im, "RGBA")

    def box(self, x, y, w, h, fill=CARD, r=5, line=None, lw=1):
        self.d.rounded_rectangle([x * _S, y * _S, (x + w) * _S, (y + h) * _S], r * _S, fill=fill, outline=line, width=int(lw * _S))

    def text(self, x, y, t, size=11, col=TXT, anchor="mm"):
        self.d.text((x * _S, y * _S), t, font=_F.truetype(_FD, int(size * _S)), fill=col, anchor=anchor)

    def line(self, pts, col=TXT, w=2):
        self.d.line([(a * _S, b * _S) for a, b in pts], fill=col, width=int(w * _S), joint="curve")
        for a, b in (pts[0], pts[-1]):
            self.dot(a, b, w / 2, col)

    def dot(self, x, y, r, col=ACC):
        self.d.ellipse([(x - r) * _S, (y - r) * _S, (x + r) * _S, (y + r) * _S], fill=col)

    def poly(self, pts, col):
        self.d.polygon([(a * _S, b * _S) for a, b in pts], fill=col)

    def cube(self, x, y, s, col=(78, 132, 205)):
        a, b = s * 0.87, s * 0.5
        sh = lambda k: tuple(min(255, int(c * k)) for c in col)
        self.poly([(x, y - s), (x + a, y - b), (x, y), (x - a, y - b)], sh(1.2))
        self.poly([(x - a, y - b), (x, y), (x, y + s), (x - a, y + b)], sh(0.85))
        self.poly([(x + a, y - b), (x, y), (x, y + s), (x + a, y + b)], sh(0.5))

    def mouse(self, x, y):
        self.poly([(x, y), (x, y + 15), (x + 3.6, y + 11.6), (x + 6.4, y + 17.4), (x + 8.8, y + 16.2), (x + 6, y + 10.6), (x + 10.6, y + 10.4)], "#101113")
        self.poly([(x + 1, y + 2.4), (x + 1, y + 12.4), (x + 3.9, y + 9.7), (x + 6.9, y + 15.8), (x + 7.4, y + 15.5), (x + 4.6, y + 9.6), (x + 8.3, y + 9.5)], "#ffffff")

    def out(self):
        return self.im.resize((W, H), _I.LANCZOS)


def _write(name, frames):
    strip = _I.new("RGB", (W * len(frames), H))
    for i, f in enumerate(frames):
        strip.paste(f, (i * W, 0))
    strip.quantize(200, method=_I.Quantize.MEDIANCUT, dither=_I.Dither.NONE).save(os.path.join(OUT, name + ".png"), optimize=True)
    print("explainer", name, flush=True)


def drawn(idname, props=None):
    k = EX.key(idname, props)

    def deco(fn):
        def make():
            fr = []
            for i in range(FRAMES):
                p = Pen()
                fn(p, i / (FRAMES - 1), i)
                fr.append(p.out())
            _write(k, fr)
        CLIPS[k] = (make, idname, props)
        return fn
    return deco


def over(idname, props=None):
    """Draw on top of a rendered clip (a grade, a distance)."""
    k = EX.key(idname, props)
    first = CLIPS[k][0]

    def deco(fn):
        def make():
            first()
            s = _I.open(os.path.join(OUT, k + ".png")).convert("RGB")
            fr = []
            for i in range(FRAMES):
                p = Pen(s.crop((i * W, 0, i * W + W, H)))
                fn(p, i / (FRAMES - 1), i)
                fr.append(p.out())
            _write(k, fr)
        CLIPS[k] = (make, idname, props)
        return fn
    return deco


@over("modpro.ruler")
def _(p, t, i):
    p.box(92, 8, 56, 20)
    p.text(120, 18, f"{2.2 * ease((t - 0.08) / 0.84):.2f} m", 11)


@over("modpro.scale_check")
def _(p, t, i):
    if i >= HOLD:
        p.box(142, 8, 90, 20)
        p.text(187, 18, "Scale not applied", 9, "#ff8a8a")


@over("modpro.topo_lock")
def _(p, t, i):
    if i >= HOLD:
        p.box(196, 24, 26, 20, ACC, 4)
        p.d.arc([202 * _S, 10 * _S, 216 * _S, 34 * _S], 180, 360, fill=ACC, width=3 * _S)
        p.dot(209, 34, 3, CARD)


@over("modpro.topo_guide")
def _(p, t, i):
    if i >= HOLD:
        p.box(192, 12, 36, 36, CARD, 7)
        p.text(210, 30, "C", 20, ACC)


@over("modpro.topo_guide_report")
def _(p, t, i):
    for j, (c, s) in enumerate((("#ff5a5f", "Pole"), (ACC, "N-gon"), (ACC, "Triangle"))):
        if i >= HOLD + 1 + 2 * j:
            p.box(160, 12 + j * 26, 72, 21)
            p.dot(171, 22.5 + j * 26, 3.5, c)
            p.text(180, 22.5 + j * 26, s, 9, anchor="lm")


@over("modpro.qc_run")
def _(p, t, i):
    for j, (ok_, s) in enumerate(((1, "UVs"), (0, "N-gons"), (1, "Naming"))):
        if i >= HOLD + 1 + 2 * j:
            p.box(160, 12 + j * 26, 72, 21)
            x, y = 171, 22.5 + j * 26
            p.line([(x - 4, y), (x - 1, y + 3), (x + 4, y - 4)], "#6fd08c", 1.8) if ok_ else (p.line([(x - 3, y - 3), (x + 3, y + 3)], "#ff5a5f", 1.8), p.line([(x - 3, y + 3), (x + 3, y - 3)], "#ff5a5f", 1.8))
            p.text(180, y, s, 9, anchor="lm")


def _file(p, x, y, label, a=1.0, sub=None, col=ACC):
    w, h = 62, 78
    p.box(x - w / 2, y - h / 2, w, h, CARD, 6)
    p.poly([(x + w / 2 - 17, y - h / 2), (x + w / 2, y - h / 2 + 17), (x + w / 2, y - h / 2 - 1)], BGC)
    p.poly([(x + w / 2 - 17, y - h / 2), (x + w / 2, y - h / 2 + 17), (x + w / 2 - 17, y - h / 2 + 17)], LINE_)
    p.text(x, y + 9, label, 15, col)
    if sub:
        p.text(x, y + 26, sub, 9, MUT)


for _pr, _lab, _sub in (("FBX_UNITY", "FBX", "Unity"), ("FBX_UNREAL", "FBX", "Unreal"), ("GLB", "GLB", "web"), ("OBJ", "OBJ", "mesh"), ("STL", "STL", "3D print")):
    def _f(p, t, i, lab=_lab, sub=_sub):
        e = ease((t - 0.15) / 0.5)
        _file(p, 168, 75, lab, sub=sub)
        x = 62 + 106 * e
        if e < 0.98:
            p.cube(x, 75, 30 * (1 - 0.75 * e))
        else:
            p.line([(158, 50), (165, 57), (179, 42)], "#6fd08c", 4)
    drawn("modpro.export", {"preset": _pr})(_f)


def _cage(lab):
    def f(p, t, i):
        e = ease((t - 0.15) / 0.5)
        _file(p, 168, 75, lab, sub="creases")
        x, s = 62 + 106 * e, 30 * (1 - 0.75 * e)
        if e < 0.98:
            p.cube(x, 75, s)
            a, b = s * 0.87, s * 0.5
            p.line([(x - a, 75 - b), (x, 75), (x + a, 75 - b), (x, 75 - s), (x - a, 75 - b)], "#f04ae6", 2)
        else:
            p.line([(158, 50), (165, 57), (179, 42)], "#6fd08c", 4)
    return f


drawn("modpro.export_abc_cage")(_cage("ABC"))
drawn("modpro.export_usd_cage")(_cage("USD"))


@drawn("modpro.kit_save")
def _(p, t, i):
    e = ease((t - 0.1) / 0.5)
    p.box(146, 36, 74, 78, CARD, 7)
    for k, (x, y, s, c) in enumerate(((48, 62, 17, (78, 132, 205)), (84, 84, 13, (160, 165, 172)), (50, 102, 11, (230, 150, 50)))):
        tx, ty = 183 + (x - 62) * 0.5, 68 + (y - 80) * 0.5
        p.cube(x + (tx - x) * e, y + (ty - y) * e, s * (1 - 0.45 * e), c)
    if t > 0.65:
        p.text(183, 103, "My Kit", 10)


def _panel(p, x=70, y=10, w=100, h=130, card=CARD):
    p.box(x, y, w, h, card, 7)


@drawn("modpro.tour")
def _(p, t, i):
    k = min(int(t * 4), 3)
    _panel(p, 20, 12, 84, 126)
    for j in range(4):
        p.box(27, 20 + j * 29, 70, 23, CARD2, 4, ACC if j == k else None, 1.6)
        p.box(33, 28 + j * 29, 34, 6, LINE_, 2)
    y = 31.5 + k * 29
    p.line([(99, y), (120, y)], ACC, 1.5)
    yy = min(max(y - 22, 12), 94)
    p.box(120, yy, 102, 44, CARD, 6)
    p.box(129, yy + 9, 58, 6, TXT, 2)
    p.box(129, yy + 21, 82, 5, LINE_, 2)
    p.box(129, yy + 31, 68, 5, LINE_, 2)


def _key(p, x, y, s, on=False, w=24):
    p.box(x, y, w, 24, ACC if on else CARD, 4)
    p.text(x + w / 2, y + 12, s, 10, "#1b1c1e" if on else TXT)


@drawn("modpro.shortcut_sheet")
def _(p, t, i):
    e = ease(t / 0.35)
    _key(p, 10, 116, "?", True)
    h = 128 * e
    if h > 14:
        p.box(44, 11 + (128 - h) / 2, 184, h, CARD, 7)
    if e > 0.95:
        for c in range(2):
            for r in range(5):
                if t > 0.35 + 0.05 * (r + c * 2):
                    p.box(54 + c * 88, 21 + r * 23, 18, 16, CARD2, 3)
                    p.text(63 + c * 88, 29 + r * 23, "BSDXWRTVAG"[r + c * 5], 8.5, ACC)
                    p.box(79 + c * 88, 26 + r * 23, 46, 6, LINE_, 2)


@drawn("modpro.shortcuts")
def _(p, t, i):
    p.box(30, 20, 180, 110, CARD, 7)
    for r in range(4):
        p.box(40, 34 + r * 24, 76, 6, LINE_, 2)
        if r != 1:
            p.box(160, 27 + r * 24, 38, 19, CARD2, 4)
            p.text(179, 36.5 + r * 24, ("D", "", "S", "X")[r], 9)
    wait = 0.3 < t < 0.6
    p.box(160, 51, 38, 19, CARD2, 4, ACC if t > 0.25 else None, 1.5)
    p.text(179, 60.5, "B" if t < 0.3 else ("…" if wait else "K"), 9, ACC if t > 0.3 else TXT)
    if t < 0.65:
        p.mouse(186 + 20 * max(0, 0.3 - t), 62 + 50 * max(0, 0.3 - t))


@drawn("modpro.bug_report")
def _(p, t, i):
    p.box(22, 30, 84, 90, CARD, 6)
    for r in range(5):
        p.box(31, 41 + r * 15, (60, 44, 66, 38, 52)[r], 5, "#ff5a5f" if r in (1, 3) else LINE_, 2)
    e = ease((t - 0.2) / 0.4)
    p.line([(114, 75), (114 + 24 * e, 75)], ACC, 2.5)
    if e > 0.9:
        p.poly([(138, 69), (147, 75), (138, 81)], ACC)
        p.box(156, 34, 62, 84, CARD, 6)
        p.box(173, 28, 28, 12, LINE_, 4)
        for r in range(4):
            if t > 0.6 + 0.07 * r:
                p.box(165, 52 + r * 15, (44, 34, 42, 28)[r], 5, TXT if r == 0 else MUT, 2)


@drawn("modpro.feedback")
def _(p, t, i):
    e = ease((t - 0.62) / 0.33)
    y = 24 - 120 * e
    p.box(44, y, 152, 78, CARD, 10)
    p.poly([(70, y + 76), (92, y + 76), (70, y + 94)], CARD)
    for r in range(3):
        k = min(max(t * 6 - r, 0), 1)
        if k > 0.05:
            p.box(58, y + 16 + r * 18, (118, 96, 70)[r] * k, 7, TXT if r == 0 else MUT, 2)
    p.box(140, 118, 72, 22, ACC if t > 0.5 else LINE_, 5)
    p.text(176, 129, "Send", 10, "#1b1c1e" if t > 0.5 else TXT)


@drawn("modpro.check_update")
def _(p, t, i):
    e = ease(t / 0.7)
    p.box(30, 46, 180, 58, CARD, 8)
    p.text(44, 64, "Mako Mesh", 11, anchor="lm")
    p.text(196, 64, "New version" if t > 0.3 else "Looking…", 9.5, ACC if t > 0.3 else MUT, "rm")
    p.box(44, 82, 152, 7, CARD2, 3)
    p.box(44, 82, max(152 * e, 7), 7, ACC, 3)


def _menu(p, x, y, rows, hot, head=None):
    p.box(x, y, 92, 12 + 19 * len(rows), CARD, 6, LINE_, 1)
    for j, r in enumerate(rows):
        if j == hot:
            p.box(x + 5, y + 6 + j * 19, 82, 18, ACC, 4)
        p.text(x + 13, y + 15 + j * 19, r, 9.5, "#1b1c1e" if j == hot else TXT, "lm")


@drawn("modpro.smart_menu")
def _(p, t, i):
    edge = t > 0.5
    p.cube(66, 78, 38)
    a, b = 33, 19
    if edge:
        p.line([(66 - a, 78 - b), (66, 78), (66 + a, 78 - b)], ACC, 3)
    else:
        p.poly([(66, 40), (66 + a, 78 - b), (66, 78), (66 - a, 78 - b)], (255, 176, 32, 220))
    if 0.08 < t < 0.48 or t > 0.58:
        _menu(p, 128, 30, ("Bevel", "Crease", "Seam", "Slide") if edge else ("Inset", "Extrude", "Stencils", "Plating"), 0 if t % 0.5 > 0.2 else -1)


@drawn("wm.call_menu", {"name": "MODPRO_MT_profiles"})
def _(p, t, i):
    k = 0 if t < 0.35 else (1 if t < 0.7 else 2)
    _menu(p, 18, 32, ("Modeling", "Retopo", "Hard S"), k)
    _panel(p, 136, 14, 84, 122)
    n = (6, 4, 8)[k]
    col = (BLU, "#6fd08c", ACC)[k]
    for j in range(n):
        p.box(144 + (j % 2) * 36, 24 + (j // 2) * 27, 32, 22, CARD2, 4)
        p.box(154 + (j % 2) * 36, 30 + (j // 2) * 27, 12, 10, col, 2)


@drawn("modpro.maya_keys")
def _(p, t, i):
    k = min(int(t * 3), 2)
    for j, s in enumerate("WER"):
        _key(p, 26 + j * 30, 112, s, j == k)
    x, y = 150, 82
    if k == 0:
        for (dx, dy), c in (((52, 20), "#e5484d"), ((-6, -56), "#5b93d6"), ((-44, 26), "#6fbf5a")):
            p.line([(x, y), (x + dx, y + dy)], c, 3)
            p.dot(x + dx, y + dy, 5, c)
    elif k == 1:
        for w_, h_, c in ((46, 46, LINE_), (46, 17, "#6fbf5a"), (17, 46, "#e5484d")):
            p.d.ellipse([(x - w_) * _S, (y - 8 - h_) * _S, (x + w_) * _S, (y - 8 + h_) * _S], outline=c, width=3 * _S)
    else:
        for (dx, dy), c in (((52, 20), "#e5484d"), ((-6, -56), "#5b93d6"), ((-44, 26), "#6fbf5a")):
            p.line([(x, y), (x + dx, y + dy)], c, 3)
            p.box(x + dx - 5, y + dy - 5, 10, 10, c, 1)
    p.text(56, 40, ("Move", "Rotate", "Scale")[k], 15)


def _ui(p, c, x0=0, x1=240):
    """A tiny Blender window in the colours of a theme (only between x0 and x1)."""
    q = Pen()
    q.box(0, 0, 240, 150, "#" + c["bg"], 0)
    q.box(0, 0, 240, 13, "#" + c["panel"], 0)
    for j in range(5):
        q.box(8 + j * 24, 4, 17, 5, "#" + (c["text"] if j == 0 else c["muted"]), 2)
    for y in range(13, 150):
        f = (y - 13) / 137
        a, b = (tuple(int(c[k][m:m + 2], 16) for m in (0, 2, 4)) for k in ("vp_hi", "vp_lo"))
        q.d.rectangle([0, y * _S, 158 * _S, (y + 1) * _S], fill=tuple(int(a[m] + (b[m] - a[m]) * f) for m in range(3)))
    for j in range(7):
        q.line([(j * 30 - 30, 150), (50 + j * 10, 78)], "#" + c["grid"], 0.8)
    q.cube(76, 86, 27, (120, 122, 126))
    q.box(160, 15, 80, 135, "#" + c["panel"], 0)
    for r in range(5):
        on = r == 1
        q.box(166, 22 + r * 25, 68, 19, "#" + (c["sel"] if on else c["card"]), 4, "#" + c["line"], 0.6)
        q.box(172, 29 + r * 25, 30, 5, "#" + (c["sel_text"] if on else c["text"]), 2)
        q.box(216, 29 + r * 25, 11, 5, "#" + (c["accent"] if on and not c["invert"] else c["dim"]), 2)
    p.im.paste(q.im.crop((int(x0 * _S), 0, int(x1 * _S), H * _S)), (int(x0 * _S), 0))


_BL = dict(bg="1d1d1d", panel="303030", card="545454", hover="656565", line="3d3d3d", text="e6e6e6", muted="a6a6a6", dim="7a7a7a", accent="71a8ff",
           sel="4772b3", sel_text="ffffff", vp_hi="3f3f3f", vp_lo="393939", grid="4d4d4d", invert=False)


def _theme(key):
    def f(p, t, i):
        from modpro import themes as TH
        new = _BL if key == "DEFAULT" else TH.THEMES[key]
        _ui(p, TH.THEMES["MONO"] if key == "DEFAULT" else _BL)
        x = 240 * ease((t - 0.2) / 0.5)
        if x > 1:
            _ui(p, new, 0, x)
            if x < 239:
                p.line([(x, 0), (x, 150)], ACC, 1.5)
    return f


for _k in ("DEFAULT", "MONO", "MIDNIGHT", "OBSIDIAN", "GRAPHITE", "SMOKE", "STEEL", "INK"):
    drawn("modpro.mako_theme", {"theme": _k})(_theme(_k))


@drawn("modpro.reset_panel_layout")
def _(p, t, i):
    e = ease((t - 0.25) / 0.5)
    p.box(12, 12, 216, 126, "#2a2b2e", 6)
    w = lambda a, b: a + (b - a) * e
    for (x, y), (tx, ty), c in (((30, 26), (166, 18), BLU), ((96, 74), (166, 58), "#6fd08c"), ((40, 92), (166, 98), ACC)):
        p.box(w(x, tx), w(y, ty), 56, 34, CARD, 5, None if e > 0.95 else LINE_, 1)
        p.box(w(x, tx) + 7, w(y, ty) + 7, 20, 5, c, 2)
        p.box(w(x, tx) + 7, w(y, ty) + 18, 42, 8, CARD2, 2)


@drawn("modpro.reset_section_order")
def _(p, t, i):
    e = ease((t - 0.25) / 0.5)
    _panel(p, 64, 8, 112, 134)
    for j, (k, s) in enumerate(((3, "Create"), (0, "Edit"), (2, "Hard S"), (1, "Cuts"))):
        y = 17 + 31 * (k + (j - k) * e)
        p.box(72, y, 96, 25, CARD2, 4)
        p.box(79, y + 8, 9, 9, (BLU, "#6fd08c", ACC, "#ff5a5f")[j], 2)
        p.text(96, y + 12.5, s, 10, anchor="lm")


def _rock(p, x, y, s, c):
    p.poly([(x - s, y + s * 0.5), (x - s * 0.7, y - s * 0.5), (x, y - s * 0.8), (x + s * 0.8, y - s * 0.3), (x + s, y + s * 0.5)], c)


@drawn("modpro.scatter_drawer", {"which": "look"})
def _(p, t, i):
    e = 0.25 + 0.6 * ease(t)
    p.box(12, 16, 96, 118, CARD, 7)
    for r, (c, v) in enumerate((("#a7adb4", e), ("#8a6b4c", 1 - e))):
        _rock(p, 30, 46 + r * 44, 10, c)
        p.box(46, 43 + r * 44, 52, 6, CARD2, 3)
        p.box(46, 43 + r * 44, max(52 * v, 6), 6, ACC, 3)
        p.text(98, 34 + r * 44, f"{v * 100:.0f}%", 8.5, MUT, "rm")
    p.poly([(120, 112), (166, 40), (234, 60), (200, 138)], "#4a78ad")
    R = [(150, 80), (172, 62), (196, 70), (214, 82), (142, 104), (166, 98), (188, 96), (204, 108), (172, 120), (190, 124)]
    for j, (x, y) in enumerate(R):
        _rock(p, x, y, 6.5, "#a7adb4" if (j * 7 % 10) / 10 < e else "#8a6b4c")


@drawn("modpro.scatter_drawer", {"which": "rules"})
def _(p, t, i):
    e = ease(t)
    p.box(12, 40, 96, 64, CARD, 7)
    p.text(22, 56, "Max slope", 9.5, anchor="lm")
    a = 75 - 60 * e
    p.text(98, 56, f"{a:.0f}°", 9.5, ACC, "rm")
    p.box(22, 80, 76, 6, CARD2, 3)
    p.box(22, 80, 76 * a / 90, 6, ACC, 3)
    P_ = [(120, 120), (140, 112), (164, 60), (178, 48), (200, 50), (222, 96), (236, 100)]
    p.poly(P_ + [(236, 140), (120, 140)], "#4a78ad")
    for s, e_ in zip(P_, P_[1:]):
        sl = abs(math.degrees(math.atan2(s[1] - e_[1], e_[0] - s[0])))
        for k in ((0.5,) if e_[0] - s[0] < 18 else (0.25, 0.75)):
            x, y = s[0] + (e_[0] - s[0]) * k, s[1] + (e_[1] - s[1]) * k
            if sl < a:
                _rock(p, x, y - 4, 6, "#a7adb4")


def _steps_cube(p, x, y, s, k):
    """A part that grows by a detail at a time."""
    p.cube(x, y, s)
    if k > 0:
        p.cube(x, y - s * 1.0, s * 0.5, (150, 156, 164))
    if k > 1:
        p.poly([(x + s * 0.25, y + s * 0.1), (x + s * 0.62, y - s * 0.11), (x + s * 0.62, y + s * 0.38), (x + s * 0.25, y + s * 0.59)], "#16181b")
    if k > 2:
        p.cube(x, y - s * 1.5, s * 0.26, (230, 150, 50))


@drawn("modpro.timelapse_record")
def _(p, t, i):
    k = min(int(t * 4), 3)
    _steps_cube(p, 78, 84, 38, k)
    p.box(10, 10, 62, 20, CARD, 4)
    p.dot(21, 20, 4, "#ee4444" if i % 2 == 0 else "#7a2a2a")
    p.text(30, 20.5, f"REC {k + 1}", 10, anchor="lm")
    for j in range(k + 1):
        p.box(156, 10 + j * 34, 62, 30, CARD, 3)
        _steps_cube(p, 187, 27 + j * 34, 8, j)


@drawn("modpro.timelapse_video")
def _(p, t, i):
    e = ease(t / 0.4)
    for j in range(4):
        x0, y0 = 14 + (j % 2) * 48, 30 + (j // 2) * 46
        x, y = x0 + (128 - x0) * e, y0 + (50 - y0) * e
        if e < 0.97:
            p.box(x, y, 42, 38, CARD, 3)
            _steps_cube(p, x + 21, y + 24, 9, j)
    if t > 0.3:
        p.box(112, 26, 112, 98, CARD, 6)
        k = min(int((t - 0.3) / 0.7 * 4), 3)
        _steps_cube(p, 168, 82, 24, k)
        p.box(122, 112, 92, 4, CARD2, 2)
        p.box(122, 112, max(92 * (t - 0.3) / 0.7, 4), 4, ACC, 2)


@drawn("modpro.timelapse_settings")
def _(p, t, i):
    a = math.radians(200 + 300 * t)
    p.d.ellipse([40 * _S, 62 * _S, 200 * _S, 126 * _S], outline=LINE_, width=int(1.5 * _S))
    x, y = 120 + 80 * math.cos(a), 94 + 32 * math.sin(a)

    def cam():
        p.box(x - 11, y - 8, 22, 16, ACC, 3)
        q = math.copysign(1, 120 - x)
        p.poly([(x + q * 10, y), (x + q * 18, y - 6), (x + q * 18, y + 6)], ACC)
    if math.sin(a) < 0:
        cam()
    _steps_cube(p, 120, 84, 30, 3)
    if math.sin(a) >= 0:
        cam()
