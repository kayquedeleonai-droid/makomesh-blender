# Mako Mesh — Where and how to place a part from the Edit Mode selection
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Work out where and how to place a part from the Edit Mode selection."""

import bmesh
from mathutils import Matrix, Vector


def _frame(z, x_hint):
    z = z.normalized()
    x = x_hint - z * x_hint.dot(z)
    if x.length < 1e-6:
        x = Vector((1, 0, 0)) if abs(z.x) < 0.9 else Vector((0, 1, 0))
        x = x - z * x.dot(z)
    x.normalize()
    y = z.cross(x)
    return Matrix((x, y, z)).transposed()


def selection_frame(obj):
    """Return (world_matrix, width, depth) of the selection, or None.

    Matrix Z = selection normal (outwards), origin = selection centre.
    Everything in world coordinates, so the object's scale / rotation are respected.
    """
    bm = bmesh.from_edit_mesh(obj.data)
    mw = obj.matrix_world
    nmat = mw.to_3x3().inverted_safe().transposed()

    def W(co):
        return mw @ co

    def WN(n):
        v = nmat @ n
        return v.normalized() if v.length > 1e-9 else Vector((0, 0, 1))

    faces = [f for f in bm.faces if f.select]
    edges = [e for e in bm.edges if e.select]
    verts = [v for v in bm.verts if v.select]
    if not verts:
        return None

    if faces:
        tot_a, center, normal = 0.0, Vector(), Vector()
        for f in faces:
            pts = [W(v.co) for v in f.verts]
            n = WN(f.normal)
            a = max(1e-12, f.calc_area())
            center += sum(pts, Vector()) / len(pts) * a
            normal += n * a
            tot_a += a
        center /= tot_a
        normal = normal.normalized() if normal.length > 1e-9 else Vector((0, 0, 1))
        big = max(faces, key=lambda f: f.calc_area())
        e = max(big.edges, key=lambda e: e.calc_length())
        x_hint = W(e.verts[1].co) - W(e.verts[0].co)
        pts = {v for f in faces for v in f.verts}
    elif edges:
        center = sum((W((e.verts[0].co + e.verts[1].co) / 2) for e in edges), Vector()) / len(edges)
        normal = Vector()
        for e in edges:
            for f in e.link_faces:
                normal += WN(f.normal)
            if not e.link_faces:
                normal += WN(e.verts[0].normal) + WN(e.verts[1].normal)
        normal = normal.normalized() if normal.length > 1e-9 else Vector((0, 0, 1))
        e = max(edges, key=lambda e: e.calc_length())
        x_hint = W(e.verts[1].co) - W(e.verts[0].co)
        pts = {v for e in edges for v in e.verts}
    else:
        center = sum((W(v.co) for v in verts), Vector()) / len(verts)
        normal = sum((WN(v.normal) for v in verts), Vector())
        normal = normal.normalized() if normal.length > 1e-9 else Vector((0, 0, 1))
        v0 = verts[0]
        x_hint = (W(v0.link_edges[0].other_vert(v0).co) - W(v0.co)) if v0.link_edges else Vector((1, 0, 0))
        pts = set(verts)

    rot = _frame(normal, x_hint)
    inv = rot.transposed()
    loc = [inv @ (W(v.co) - center) for v in pts]
    w = max(p.x for p in loc) - min(p.x for p in loc)
    d = max(p.y for p in loc) - min(p.y for p in loc)

    if not faces:
        # vertex or edge: use the average length of the edges around it
        lens = [(W(e.verts[0].co) - W(e.verts[1].co)).length for v in pts for e in v.link_edges]
        avg = sum(lens) / len(lens) if lens else 1.0
        if edges:
            w, d = max(w, avg * 0.5), max(d, avg * 0.5)
        else:
            w = d = avg

    m = rot.to_4x4()
    m.translation = center
    return m, max(w, 1e-4), max(d, 1e-4)
