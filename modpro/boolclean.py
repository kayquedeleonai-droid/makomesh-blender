# Mako Mesh — Boolean Cleanup: tidy a part's cuts while they stay live
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Boolean Cleanup: tidy a part's cuts and say what was fixed — while the cuts stay live and editable.

By default the cutters stay live: the History step cleans the part's own mesh, and a "Cut Weld" modifier right after
the cuts welds the seam points of the live result (moving or resizing a pocket later is still cleaned). The report
also looks at the evaluated result (open edges, zero-area faces, slivers, n-gons) and the redo panel has a Select
button for each kind of problem. "Apply Cuts First" is the old destructive path (the cutters are deleted).

In order: weld doubles, merge near points along the cut seams (a wider weld only on the hard edges the cuts make),
collapse tiny edges, fix zero-area / sliver faces (merged into their neighbour, not deleted, so no holes), dissolve the
coplanar splits a boolean leaves on flat areas (rebuilding clean n-gons; the same on every History rebuild), drop
points left in the middle of straight edges, remove loose bits, optionally turn the flat n-gon caps into quads, and
make the normals consistent. One editable History step; the report lists each fix.

What Mako had already: Clean + Bevel (bevels.py) runs a lighter clean (weld, degenerate, flat dissolve) inside its
bevel step and Apply Cuts drops zero-area faces (which can open holes). This step is the full cleanup on its own,
keeps the part closed, and reports.
"""

from math import radians

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty
from mathutils import Vector

from . import hsteps


def _upd(self, context):
    from . import history
    history._step_upd(self, context)


hsteps.fields({
    "bc_seam": FloatProperty(name="Seam Merge", default=0.0, min=0.0, subtype='DISTANCE', precision=5, update=_upd,
                             description="Merge points closer than this along the cut seams (hard edges). "
                                         "0 = automatic (0.01% of the part's size)"),
    "bc_short": FloatProperty(name="Tiny Edges", default=1e-4, min=0.0, max=0.05, precision=5, update=_upd,
                              description="Collapse edges shorter than this fraction of the part's size"),
    "bc_quads": BoolProperty(name="Quads on Flat Caps", default=False, update=_upd,
                             description="Turn the flat n-gons (caps, hole floors) into quads"),
    "bc_normals": BoolProperty(name="Fix Normals", default=True, update=_upd,
                               description="Make all normals point out consistently"),
    "bc_live": BoolProperty(name="Weld Live Cuts", default=True, update=_upd,
                            description="Weld the seam points of the live cut result (a Weld modifier after the cuts)"),
})

CUT_WELD = "Cut Weld"


def sync_cut_weld(obj, p, size):
    """The Weld modifier right after the live cuts (before bevels / shading), or none when there are no cuts."""
    from .hs_tools import cut_mods
    cuts = [m for m, _c, _o in cut_mods(obj)]
    m = obj.modifiers.get(CUT_WELD)
    if not cuts or not getattr(p, "bc_live", True):
        if m is not None:
            obj.modifiers.remove(m)
        return None
    if m is None or m.type != 'WELD':
        m = obj.modifiers.new(CUT_WELD, 'WELD')
        m.show_expanded = False
    m.mode = 'CONNECTED'
    d = p.bc_seam if p.bc_seam > 0 else size * 1e-4
    m.merge_threshold = max(d, p.clean_dist, 1e-7)
    last = max(list(obj.modifiers).index(c) for c in cuts)
    i = obj.modifiers.find(CUT_WELD)
    want = last + 1 if i > last else last
    if i != want:
        obj.modifiers.move(i, want)
    return m


def eval_issues(obj):
    """Problems in the evaluated result (with live cuts: what you see): open edges, zero-area faces, slivers,
    n-gons."""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    oe = obj.evaluated_get(dg)
    me = oe.to_mesh()
    bm = bmesh.new()
    try:
        bm.from_mesh(me)
    finally:
        oe.to_mesh_clear()
    try:
        return issues(bm)
    finally:
        bm.free()


def issues(bm):
    size = _size(bm)
    eps_a, eps_h = (size * 1e-5) ** 2, size * 1e-5
    zero = [f for f in bm.faces if f.calc_area() < eps_a]
    return dict(open=sum(1 for e in bm.edges if not e.is_manifold), zero=len(zero),
                sliver=len(_slivers(bm, eps_a, eps_h)) - len(zero), ngon=sum(1 for f in bm.faces if len(f.verts) > 4))

LAST = {}


def weld_doubles(bm, verts, dist):
    """remove_doubles that never joins two parts which only touch: a pair of closed (manifold) points that share no
    edge sits on two separate surfaces (the Manifold solver keeps a tangent cut apart that way) and welding them made
    a pinched edge plus an overlapping n-gon (also when one n-gon passes both points). Points on open seams and the
    ends of tiny edges still merge. Returns how many points were merged."""
    if dist <= 0 or not verts:
        return 0
    tm = bmesh.ops.find_doubles(bm, verts=list(verts), dist=dist)["targetmap"]
    keep = {}
    for a, b in tm.items():
        closed = a.is_manifold and b.is_manifold and not a.is_boundary and not b.is_boundary
        if closed and not any(e.other_vert(a) is b for e in a.link_edges):
            continue
        keep[a] = b
    if keep:
        bmesh.ops.weld_verts(bm, targetmap=keep)
    return len(keep)


def _size(bm):
    if not len(bm.verts):
        return 1.0
    lo = Vector([min(v.co[i] for v in bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in bm.verts) for i in range(3)])
    return max((hi - lo).length, 1e-6)


def _slivers(bm, eps_area, eps_h):
    """Faces with (almost) no area: tiny, or a point sitting on the opposite edge."""
    out = []
    for f in bm.faces:
        a = f.calc_area()
        if a < eps_area:
            out.append(f)
            continue
        if len(f.verts) == 3:
            le = max(f.edges, key=lambda e: e.calc_length())
            L = le.calc_length()
            if L > 0 and 2 * a / L < eps_h:
                out.append(f)
    return out


def fix_slivers(bm, eps_area, eps_h):
    """Merge each sliver into the face across its longest edge (dissolving that edge). Returns how many."""
    n = 0
    for _it in range(8):
        sl = _slivers(bm, eps_area, eps_h)
        if not sl:
            break
        edges = []
        used = set()
        for f in sl:
            if not f.is_valid:
                continue
            for e in sorted(f.edges, key=lambda e: -e.calc_length()):
                if e.is_manifold and e not in used and not any(g in used for g in e.link_faces):
                    edges.append(e)
                    used.add(e)
                    used.update(e.link_faces)
                    break
        if not edges:
            break
        before = len(bm.faces)
        bmesh.ops.dissolve_edges(bm, edges=edges, use_verts=False, use_face_split=False)
        n += before - len(bm.faces)
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=0.0)
    return n


def _shells(bm):
    left = set(bm.faces)
    out = []
    while left:
        f0 = left.pop()
        comp = [f0]
        stack = [f0]
        while stack:
            f = stack.pop()
            for e in f.edges:
                for g in e.link_faces:
                    if g in left:
                        left.discard(g)
                        comp.append(g)
                        stack.append(g)
        out.append(comp)
    return out


def _shell_volume(faces):
    v = 0.0
    for f in faces:
        vs = [x.co for x in f.verts]
        for i in range(1, len(vs) - 1):
            v += vs[0].dot(vs[i].cross(vs[i + 1])) / 6.0
    return v


def fix_normals(bm):
    """Consistent normals per shell, never turning a cavity inside out: each shell is made consistent with the
    way most of its area already faces; then a shell that encloses negative volume is flipped only if no other
    shell surrounds it (a real cavity stays as it is). Returns how many faces were flipped."""
    from mathutils.bvhtree import BVHTree
    bm.normal_update()
    before = {f: f.normal.copy() for f in bm.faces}
    shells = _shells(bm)
    for comp in shells:                 # consistent winding per shell (recalc), then the majority's way round
        bmesh.ops.recalc_face_normals(bm, faces=comp)
    bm.normal_update()
    for comp in shells:
        a_flip = sum(f.calc_area() for f in comp if f.normal.dot(before[f]) < 0)
        a_all = sum(f.calc_area() for f in comp)
        if a_flip > a_all / 2:
            bmesh.ops.reverse_faces(bm, faces=comp)
    bm.normal_update()
    if len(shells) > 1:
        for k, comp in enumerate(shells):
            if _shell_volume(comp) >= 0:
                continue
            others = [f for j, c in enumerate(shells) if j != k for f in c]
            verts = list({v for f in others for v in f.verts})
            idx = {v: i for i, v in enumerate(verts)}
            tree = BVHTree.FromPolygons([v.co for v in verts], [[idx[v] for v in f.verts] for f in others])
            p = comp[0].calc_center_median()
            hits, start, d = 0, p, Vector((0.5773, 0.5774, 0.5774))
            for _i in range(256):
                loc, _n, _i2, _dist = tree.ray_cast(start, d)
                if loc is None:
                    break
                hits += 1
                start = loc + d * 1e-6
            if hits % 2 == 0:
                bmesh.ops.reverse_faces(bm, faces=comp)
    elif shells and _shell_volume(shells[0]) < 0:
        bmesh.ops.reverse_faces(bm, faces=shells[0])
    bm.normal_update()
    return sum(1 for f, n in before.items() if f.is_valid and f.normal.dot(n) < 0)


def _pairs_around(e):
    """The faces of a non-manifold edge paired into the solid wedges between them (two parts touching along an edge:
    4 faces = 2 pairs). None when the faces don't pair up cleanly."""
    from math import atan2
    v1, v2 = e.verts
    axis = v2.co - v1.co
    if axis.length < 1e-12:
        return None
    axis.normalize()
    ref = None
    items = []
    for l in e.link_loops:
        f = l.face
        c = f.calc_center_median() - v1.co
        w = c - axis * c.dot(axis)
        if w.length < 1e-12:
            return None
        w.normalize()
        if ref is None:
            ref = w
        y = axis.cross(ref)
        items.append((atan2(w.dot(y), w.dot(ref)), f, w, l.vert is v1))
    items.sort(key=lambda t: t[0])
    n = len(items)
    for start in (0, 1):                       # wedges alternate solid / empty: try both phases
        pairs, ok = [], True
        for k in range(start, start + n, 2):
            a, b = items[k % n], items[(k + 1) % n]
            if a[3] == b[3]:                   # a manifold pair walks the edge in opposite directions
                ok = False
                break
            t = axis.cross(a[2])               # from a's wing towards b (increasing angle)
            if a[1].normal.dot(t) > 0:         # a's normal points into the wedge: the wedge is empty
                ok = False
                break
            pairs.append((a[1], b[1]))
        if ok:
            return pairs
    return None


def split_pinches(bm):
    """Two parts that touch only along an edge or at a point (a cutter tangent to a face, a cutter edge exactly on
    the part's edge): the boolean gives edges with 4 faces and bow-tie vertices, which bevels and Sharpen turn into
    holes. Give each touching part its own copy of those edges / vertices (the result is closed and manifold; the
    copies sit on the same spot, as the Manifold solver leaves them). Works on face corners, so an n-gon that passes
    the same point twice (a weld after a Manifold cut) is split too. Returns how many vertices were split."""
    bad = [e for e in bm.edges if len(e.link_faces) > 2 and len(e.link_faces) % 2 == 0]
    pairs_of = {}
    for e in bad:
        pr = _pairs_around(e)
        if pr is not None:
            pairs_of[e] = pr
    verts = {v for e in pairs_of for v in e.verts}
    verts.update(v for v in bm.verts if not v.is_manifold and v.link_faces
                 and all(len(e.link_faces) == 2 or e in pairs_of for e in v.link_edges))
    sub = {}                                   # loop (face corner) -> new vert
    split = 0
    bm.verts.index_update()
    bm.faces.index_update()
    for v in sorted(verts, key=lambda v: v.index):         # a fixed order: History rebuilds give the same mesh
        corners = [l for f in v.link_faces for l in f.loops if l.vert is v]
        parent = {l: l for l in corners}

        def find(x):
            while parent[x] is not x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def corner(f, e):
            for l in f.loops:
                if l.vert is v and (l.edge is e or l.link_loop_prev.edge is e):
                    return l
            return None
        ok = True
        for e in v.link_edges:
            lf = list(e.link_faces)
            if len(lf) == 2:
                ab = [(lf[0], lf[1])]
            elif e in pairs_of:
                ab = pairs_of[e]
            else:
                ok = len(lf) < 2
                if not ok:
                    break
                continue
            for fa, fb in ab:
                ca, cb = corner(fa, e), corner(fb, e)
                if ca is not None and cb is not None:
                    parent[find(ca)] = find(cb)
        if not ok:
            continue
        groups = {}
        for l in corners:
            groups.setdefault(find(l), []).append(l)
        if len(groups) < 2:
            continue
        for g in list(groups.values())[1:]:
            nv = bm.verts.new(v.co, v)
            for l in g:
                sub[l] = nv
            split += 1
    if not sub:
        return 0
    faces = sorted({l.face for l in sub}, key=lambda f: f.index)
    olds = []
    for f in faces:
        loops = list(f.loops)
        vs = [sub.get(l, l.vert) for l in loops]
        try:
            nf = bm.faces.new(vs, f)
        except ValueError:
            continue
        for nl, ol in zip(nf.loops, loops):
            nl.copy_from(ol)
        olds.append(f)
    edges_old = {e for f in olds for e in f.edges}
    for f in olds:
        bm.faces.remove(f)
    for e in edges_old:
        if e.is_valid and not e.link_faces:
            bm.edges.remove(e)
    for v in verts:
        if v.is_valid and not v.link_edges:
            bm.verts.remove(v)
    bm.normal_update()
    return split


def caps_to_quads(bm, angle):
    """Flat n-gons -> triangles -> quads (pairs). Returns quads made."""
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if not ngons:
        return 0
    before = {f for f in bm.faces if len(f.verts) == 4}
    res = bmesh.ops.triangulate(bm, faces=ngons, quad_method='BEAUTY', ngon_method='BEAUTY')
    tris = [f for f in res["faces"] if f.is_valid]
    bmesh.ops.join_triangles(bm, faces=tris, angle_face_threshold=angle, angle_shape_threshold=radians(180),
                             cmp_seam=False, cmp_sharp=True, cmp_uvs=False, cmp_vcols=False, cmp_materials=True)
    return sum(1 for f in bm.faces if len(f.verts) == 4 and f not in before)


def boolean_cleanup(bm, p):
    from .stepkinds import planar_dissolve
    from .hs_tools import SEAM_ATTR
    if not len(bm.faces):
        return False
    st = dict(doubles=0, seam=0, tiny=0, slivers=0, coplanar=0, collinear=0, loose=0, quads=0, flipped=0)
    size = _size(bm)
    st["loose"] = sum(1 for e in bm.edges if not e.link_faces) + sum(1 for v in bm.verts if not v.link_faces)
    st["doubles"] = weld_doubles(bm, bm.verts[:], max(p.clean_dist, 0.0))
    seam_d = p.bc_seam if p.bc_seam > 0 else size * 1e-4
    lay = bm.edges.layers.float.get(SEAM_ATTR)
    seam_v = set()
    for e in bm.edges:
        hard = e.is_manifold and e.calc_face_angle(0.0) > radians(20)
        if hard or (lay is not None and e[lay] > 0) or not e.is_manifold:
            seam_v.update(e.verts)
    if seam_v and seam_d > p.clean_dist:
        bm.verts.index_update()
        st["seam"] = weld_doubles(bm, sorted(seam_v, key=lambda v: v.index), seam_d)   # same order every rebuild
    eps_a, eps_h = (size * 1e-5) ** 2, size * 1e-5
    s0 = len(_slivers(bm, eps_a, eps_h))
    ne = len(bm.edges)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=max(p.clean_dist, 1e-7))
    short = size * p.bc_short
    if short > 0:
        tiny = [e for e in bm.edges if e.calc_length() < short]
        if tiny:
            bmesh.ops.collapse(bm, edges=tiny, uvs=True)
    st["tiny"] = max(ne - len(bm.edges), 0)
    fixed = fix_slivers(bm, eps_a, eps_h)
    st["slivers"] = max(fixed, s0 - len(_slivers(bm, eps_a, eps_h)))
    if p.dissolve_angle > 0:
        ne, nv = len(bm.edges), len(bm.verts)
        nf = len(bm.faces)
        planar_dissolve(bm, p.dissolve_angle)
        st["coplanar"] = nf - len(bm.faces)
        st["collinear"] = max(nv - len(bm.verts), 0)
    loose_e = [e for e in bm.edges if not e.link_faces]
    loose_v = [v for v in bm.verts if not v.link_edges]
    if loose_e:
        bmesh.ops.delete(bm, geom=loose_e, context='EDGES')
    loose_v = [v for v in bm.verts if not v.link_edges]
    if loose_v:
        bmesh.ops.delete(bm, geom=loose_v, context='VERTS')
    if p.bc_quads:
        st["quads"] = caps_to_quads(bm, max(p.dissolve_angle, radians(1)))
    st["pinches"] = split_pinches(bm)
    if p.bc_normals and len(bm.faces):
        st["flipped"] = fix_normals(bm)
    st["non_manifold"] = sum(1 for e in bm.edges if not e.is_manifold)
    obj = getattr(p, "id_data", None)
    if obj is not None and getattr(obj, "type", None) == 'MESH':
        st["live_weld"] = sync_cut_weld(obj, p, size) is not None
    LAST.clear()
    LAST.update(st)
    return True


def summary(st):
    names = [("doubles", "doubles welded"), ("seam", "seam points merged"), ("tiny", "tiny edges collapsed"),
             ("slivers", "sliver faces fixed"), ("coplanar", "coplanar splits dissolved"),
             ("loose", "loose bits removed"), ("quads", "quads made"),
             ("pinches", "touching edges / points split"), ("flipped", "normals flipped")]
    parts = [f"{st[k]} {label}" for k, label in names if st.get(k)]
    txt = ", ".join(parts) if parts else "nothing to fix"
    if st.get("live_weld"):
        txt += "; cuts kept live (seams welded live)"
    if st.get("non_manifold"):
        txt += f" — {st['non_manifold']} open / non-manifold edges remain (Select below)"
    ev = st.get("eval")
    if ev:
        left = [f"{ev[k]} {n}" for k, n in (("open", "open edges"), ("zero", "zero-area faces"),
                                             ("sliver", "slivers")) if ev.get(k)]
        if left:
            txt += " — in the result: " + ", ".join(left)
    return txt


hsteps.kind('BOOL_CLEAN', boolean_cleanup, "Boolean Cleanup", "cleanup",
            [("clean_dist", "Weld Distance"), ("bc_seam", "Seam Merge"), ("bc_short", "Tiny Edges"),
             ("dissolve_angle", "Flat Angle"), ("bc_quads", "Quads on Flat Caps"), ("bc_normals", "Fix Normals"),
             ("bc_live", "Weld Live Cuts")],
            needs=None, mods=lambda st: {CUT_WELD}, claimed=lambda st: {CUT_WELD} if st.bc_live else set())


SELECT_KINDS = [('OPEN', "Open Edges", "Non-manifold / open edges"),
                ('ZERO', "Zero-Area Faces", "Faces with no area"),
                ('SLIVER', "Slivers", "Long thin faces (a point on the opposite edge)"),
                ('NGON', "N-gons", "Faces with more than 4 sides")]


def select_problems(bm, kind):
    size = _size(bm)
    eps_a, eps_h = (size * 1e-5) ** 2, size * 1e-5
    for x in list(bm.verts) + list(bm.edges) + list(bm.faces):
        x.select = False
    n = 0
    if kind == 'OPEN':
        for e in bm.edges:
            if not e.is_manifold:
                e.select_set(True)
                n += 1
        return n
    if kind == 'ZERO':
        faces = [f for f in bm.faces if f.calc_area() < eps_a]
    elif kind == 'SLIVER':
        faces = _slivers(bm, eps_a, eps_h)
    else:
        faces = [f for f in bm.faces if len(f.verts) > 4]
    for f in faces:
        f.select_set(True)
    return len(faces)


class MODPRO_OT_boolean_cleanup_select(bpy.types.Operator):
    """Select one kind of problem the Boolean Cleanup report found (in Edit Mode)"""
    bl_idname = "modpro.boolean_cleanup_select"
    bl_label = "Select Problems"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(name="Kind", items=SELECT_KINDS, default='OPEN')

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        from .hs_tools import cut_mods
        obj = context.active_object
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(obj.data)
        n = select_problems(bm, self.kind)
        context.tool_settings.mesh_select_mode = (False, self.kind == 'OPEN', self.kind != 'OPEN')
        bmesh.update_edit_mesh(obj.data)
        label = dict((k, l) for k, l, _d in SELECT_KINDS)[self.kind].lower()
        if not n and cut_mods(obj):
            self.report({'INFO'}, f"No {label} in the part's own mesh; the live cut result is only editable after "
                                  f"Apply Cuts")
        else:
            self.report({'INFO'}, f"{n} {label} selected")
        return {'FINISHED'}


class MODPRO_OT_boolean_cleanup(bpy.types.Operator):
    """Clean up after cuts (welds, slivers, coplanar splits, normals) and report it, with the cuts kept live"""
    bl_idname = "modpro.boolean_cleanup"
    bl_label = "Boolean Cleanup"
    bl_options = {'REGISTER', 'UNDO'}

    apply_cuts: BoolProperty(name="Apply Cuts First", default=False,
                             description="Apply the part's live cuts first (the cutters are deleted). Off: the cuts "
                                         "stay live and editable, their seams are welded live")
    live: BoolProperty(name="Weld Live Cuts", default=True,
                       description="Weld the seam points of the live cut result (a Weld modifier after the cuts)")
    weld: FloatProperty(name="Weld Distance", default=1e-5, min=0.0, subtype='DISTANCE', precision=6)
    seam: FloatProperty(name="Seam Merge", default=0.0, min=0.0, subtype='DISTANCE', precision=6,
                        description="0 = automatic (0.01% of the part's size)")
    tiny: FloatProperty(name="Tiny Edges", default=1e-4, min=0.0, max=0.05, precision=5,
                        description="Collapse edges shorter than this fraction of the part's size")
    flat_angle: FloatProperty(name="Flat Angle", default=radians(1), min=0.0, max=radians(30), subtype='ANGLE',
                              description="Faces flatter than this are merged into one n-gon (0 = keep the splits)")
    quads: BoolProperty(name="Quads on Flat Caps", default=False)
    normals: BoolProperty(name="Fix Normals", default=True)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        obj = context.active_object
        if self.apply_cuts:
            from .hs_tools import CUTTER_TAG, cut_mods
            if any(c is not None and c.get(CUTTER_TAG) is not None for _m, c, _o in cut_mods(obj)):
                if obj.data.shape_keys is not None:
                    self.report({'WARNING'}, "Boolean Cleanup: the part has shape keys, its cuts can't be applied")
                else:
                    edit = context.mode == 'EDIT_MESH'
                    if edit:
                        bpy.ops.object.mode_set(mode='OBJECT')
                    bpy.ops.modpro.apply_cutters()
                    if edit:
                        bpy.ops.object.mode_set(mode='EDIT')
        if not len(obj.data.polygons) and context.mode == 'OBJECT':
            self.report({'WARNING'}, "Boolean Cleanup: the part has no faces")
            return {'CANCELLED'}
        LAST.clear()
        st, ok = hsteps.run(context, 'BOOL_CLEAN', clean_dist=self.weld, bc_seam=self.seam, bc_short=self.tiny,
                            dissolve_angle=self.flat_angle, bc_quads=self.quads, bc_normals=self.normals,
                            bc_live=self.live)
        if not ok:
            self.report({'WARNING'}, "Boolean Cleanup failed on this mesh")
            return {'CANCELLED'}
        if st is None and obj.data.shape_keys is not None:     # direct run (shape keys): the live weld too
            from types import SimpleNamespace as NS
            sync_cut_weld(obj, NS(bc_seam=self.seam, clean_dist=self.weld, bc_live=self.live),
                          max(obj.dimensions) / max(max(obj.scale), 1e-9))
        try:
            ev = eval_issues(obj) if context.mode == 'OBJECT' else None
        except Exception:
            ev = None
        if ev:
            LAST["eval"] = ev
        self.report({'INFO'}, "Boolean Cleanup: " + summary(LAST))
        return {'FINISHED'}

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        for k in ("apply_cuts", "live", "weld", "seam", "tiny", "flat_angle", "quads", "normals"):
            lay.prop(self, k)
        found = LAST.get("eval") or {}
        box = lay.box()
        box.label(text="Result: " + (", ".join(f"{found.get(k, 0)} {n}" for k, n in
                                               (("open", "open"), ("zero", "zero-area"), ("sliver", "slivers"),
                                                ("ngon", "n-gons"))) if found else "clean"))
        row = box.row(align=True)
        for k, label, _d in SELECT_KINDS:
            row.operator("modpro.boolean_cleanup_select", text=label).kind = k


classes = (MODPRO_OT_boolean_cleanup, MODPRO_OT_boolean_cleanup_select)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
