"""Boolean Cleanup: tidy a part after its cuts are applied, and say what was fixed.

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
})

LAST = {}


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
    nv = len(bm.verts)
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=max(p.clean_dist, 0.0))
    st["doubles"] = nv - len(bm.verts)
    seam_d = p.bc_seam if p.bc_seam > 0 else size * 1e-4
    lay = bm.edges.layers.float.get(SEAM_ATTR)
    seam_v = set()
    for e in bm.edges:
        hard = e.is_manifold and e.calc_face_angle(0.0) > radians(20)
        if hard or (lay is not None and e[lay] > 0) or not e.is_manifold:
            seam_v.update(e.verts)
    if seam_v and seam_d > p.clean_dist:
        nv = len(bm.verts)
        bmesh.ops.remove_doubles(bm, verts=list(seam_v), dist=seam_d)
        st["seam"] = nv - len(bm.verts)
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
    if p.bc_normals and len(bm.faces):
        st["flipped"] = fix_normals(bm)
    st["non_manifold"] = sum(1 for e in bm.edges if not e.is_manifold)
    LAST.clear()
    LAST.update(st)
    return True


def summary(st):
    names = [("doubles", "doubles welded"), ("seam", "seam points merged"), ("tiny", "tiny edges collapsed"),
             ("slivers", "sliver faces fixed"), ("coplanar", "coplanar splits dissolved"),
             ("loose", "loose bits removed"), ("quads", "quads made"), ("flipped", "normals flipped")]
    parts = [f"{st[k]} {label}" for k, label in names if st.get(k)]
    txt = ", ".join(parts) if parts else "nothing to fix"
    if st.get("non_manifold"):
        txt += f" — {st['non_manifold']} open / non-manifold edges remain (Check Mesh → Select)"
    return txt


hsteps.kind('BOOL_CLEAN', boolean_cleanup, "Boolean Cleanup", "cleanup",
            [("clean_dist", "Weld Distance"), ("bc_seam", "Seam Merge"), ("bc_short", "Tiny Edges"),
             ("dissolve_angle", "Flat Angle"), ("bc_quads", "Quads on Flat Caps"), ("bc_normals", "Fix Normals")],
            needs=None)


class MODPRO_OT_boolean_cleanup(bpy.types.Operator):
    """Boolean Cleanup: after the cuts, weld doubles and near points on the seams, collapse tiny edges, fix sliver
faces, dissolve coplanar splits into clean n-gons (optional quads on flat caps), fix normals — and report what was
fixed. One editable History step"""
    bl_idname = "modpro.boolean_cleanup"
    bl_label = "Boolean Cleanup"
    bl_options = {'REGISTER', 'UNDO'}

    apply_cuts: BoolProperty(name="Apply Cuts First", default=True,
                             description="Apply the part's live cuts first (the cutters are deleted)")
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
                            dissolve_angle=self.flat_angle, bc_quads=self.quads, bc_normals=self.normals)
        if not ok:
            self.report({'WARNING'}, "Boolean Cleanup failed on this mesh")
            return {'CANCELLED'}
        self.report({'INFO'}, "Boolean Cleanup: " + summary(LAST))
        return {'FINISHED'}


classes = (MODPRO_OT_boolean_cleanup,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
