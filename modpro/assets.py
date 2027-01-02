# Mako Mesh — Functional parts for the Library: hinges, latches, pistons, caps, wheels, seats, controls and lights
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Parts that say what a thing does. Each is one object made from a few values (size, length, width, count): run the tool again on a
part that is there already to change them. They stand on the face under the 3D cursor or the selection, or on the cursor itself."""
import json
import math

import bmesh
import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

KEY = "mako_asset"
ITEMS = (('HINGE', "Hinge", "Two leaves and a pin with knuckles: for doors and flaps"), ('LATCH', "Latch", "A quick latch for a cover"),
         ('HANDLE', "Handle", "A grab bar on two feet"), ('PISTON', "Piston", "A cylinder and its rod with eyes at both ends"),
         ('CAP', "Fuel Cap", "A filler with a grip bar and a bolted ring"), ('WHEEL', "Wheel", "A tyre on a bolted rim"),
         ('SEAT', "Seat", "A pilot seat with side bolsters, headrest and arm rests"), ('STICK', "Control Stick", "A stick with its boot and buttons"),
         ('CONSOLE', "Console", "A desk with framed screens, keys and knobs"), ('LIGHT', "Nav Light", "A lens in a faired base"),
         ('GRILLE', "Grille", "A ring with slats that can open"))
# size, length, width, count, open
START = {'HINGE': (0.1, 1.0, 1.0, 5, 0.0), 'LATCH': (0.06, 1.0, 1.0, 1, 0.0), 'HANDLE': (0.15, 1.0, 1.0, 2, 0.0), 'PISTON': (0.3, 1.0, 1.0, 1, 0.5),
         'CAP': (0.1, 1.0, 1.0, 8, 0.0), 'WHEEL': (0.3, 1.0, 1.0, 6, 0.0), 'SEAT': (0.5, 1.0, 1.0, 1, 0.0), 'STICK': (0.2, 1.0, 1.0, 3, 0.0),
         'CONSOLE': (0.6, 1.0, 1.0, 2, 0.0), 'LIGHT': (0.06, 1.0, 1.0, 1, 0.0), 'GRILLE': (0.3, 1.0, 1.0, 7, 0.0)}


class _Kit:
    """Closed pieces collected in one bmesh."""

    def __init__(self):
        self.bm = bmesh.new()

    def _put(self, one, m=None, bevel=0.0, seg=2, angle=0.6):
        if bevel > 0:
            one.normal_update()
            es = [e for e in one.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > angle]
            bmesh.ops.bevel(one, geom=es, offset=bevel, segments=seg, profile=0.5, affect='EDGES', clamp_overlap=True)
        if m is not None:
            one.transform(m)
        me = bpy.data.meshes.new("mk")
        one.to_mesh(me)
        one.free()
        self.bm.from_mesh(me)
        bpy.data.meshes.remove(me)

    def box(self, lo, hi, bevel=0.0, m=None, seg=2, taper=1.0):
        b = bmesh.new()
        bmesh.ops.create_cube(b, size=1)
        lo, hi = Vector(lo), Vector(hi)
        for v in b.verts:
            if v.co.z > 0:
                v.co.x *= taper
                v.co.y *= taper
            v.co = (lo + hi) / 2 + Vector(a * c for a, c in zip(v.co, hi - lo))
        self._put(b, m, bevel, seg)

    def turn(self, prof, m=None, k=48):
        """prof: [(along z, radius)], from and to the axis, or a closed ring when it starts away from it."""
        b = bmesh.new()
        ring = prof[0][1] > 1e-9
        rows = []
        for z, r in prof:
            rows.append([b.verts.new((0, 0, z))] if r < 1e-9 else [b.verts.new((r * math.cos(a), r * math.sin(a), z)) for a in (math.tau * i / k for i in range(k))])
        for p, q in zip(rows, rows[1:] + (rows[:1] if ring else [])):
            for i in range(k):
                f = [p[i % len(p)], p[(i + 1) % k % len(p)], q[(i + 1) % k % len(q)], q[i % len(q)]]
                f = [v for j, v in enumerate(f) if v is not f[j - 1]]
                if len(f) > 2:
                    b.faces.new(f)
        bmesh.ops.recalc_face_normals(b, faces=b.faces[:])
        self._put(b, m)

    def rod(self, a, c, r, k=20):
        a, c = Vector(a), Vector(c)
        d = c - a
        n = d.length
        e = min(r * 0.18, n * 0.2)
        self.turn([(0, 0), (0, r - e), (e, r), (n - e, r), (n, r - e), (n, 0)], Matrix.Translation(a) @ d.to_track_quat('Z', 'Y').to_matrix().to_4x4(), k)

    def path(self, pts, r, k=16):
        """A round bar along points, closed at its ends."""
        b = bmesh.new()
        pts = [Vector(p) for p in pts]
        rows, x = [], None
        for i, p in enumerate(pts):
            t = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
            x = (t.orthogonal() if x is None else x - t * x.dot(t)).normalized()
            y = t.cross(x)
            rows.append([b.verts.new(p + (x * math.cos(a) + y * math.sin(a)) * r) for a in (math.tau * j / k for j in range(k))])
        for p, q in zip(rows, rows[1:]):
            for i in range(k):
                b.faces.new((p[i], p[(i + 1) % k], q[(i + 1) % k], q[i]))
        b.faces.new(rows[0][::-1])
        b.faces.new(rows[-1])
        bmesh.ops.recalc_face_normals(b, faces=b.faces[:])
        self._put(b)

    def bolt(self, at, r, n=(0, 0, 1)):
        m = Matrix.Translation(at) @ Vector(n).to_track_quat('Z', 'Y').to_matrix().to_4x4()
        self.turn([(-r * 0.2, 0), (-r * 0.2, r), (r * 0.3, r), (r * 0.45, r * 0.85), (r * 0.45, r * 0.5), (r * 0.2, r * 0.45), (r * 0.2, 0)], m, 6 * 3)


def _arc(c, r, a, b, n):
    return [(c[0] + r * math.cos(a + (b - a) * i / n), c[1] + r * math.sin(a + (b - a) * i / n)) for i in range(n + 1)]


def build(kind, size, length=1.0, width=1.0, count=3, opened=0.0):
    """A bmesh of the part, standing on z = 0 (a hinge and a piston lie along x)."""
    k, s = _Kit(), size
    if kind == 'HINGE':
        l, w, t, r = s * length, s * 0.42 * width, s * 0.035, s * 0.06
        n = max(3, count | 1)
        turn = Matrix.Translation((0, 0, r)) @ Matrix.Rotation(math.pi * 0.95 * opened, 4, 'X') @ Matrix.Translation((0, 0, -r))
        for side, m in ((1, None), (-1, turn.inverted() if opened else None)):
            k.box((-l / 2, min(r * 0.3 * side, w * side), 0), (l / 2, max(r * 0.3 * side, w * side), t), t * 0.35, m)
            for i in range(3):
                p = Vector((l * (i - 1) * 0.34, w * 0.62 * side, t))
                q = m @ p if m is not None else p
                k.bolt(q, t * 0.75, (m.to_3x3() @ Vector((0, 0, 1))) if m is not None else (0, 0, 1))
        g = l * 0.008
        for i in range(n):
            a, b = -l / 2 + l * i / n + g, -l / 2 + l * (i + 1) / n - g
            k.rod((a, 0, r), (b, 0, r), r, 24)
        k.rod((-l / 2 - r * 0.5, 0, r), (l / 2 + r * 0.5, 0, r), r * 0.5, 16)
    elif kind == 'LATCH':
        l, w, h = s * length, s * 0.45 * width, s * 0.16
        k.box((-l / 2, -w / 2, 0), (l / 2, w / 2, h * 0.3), h * 0.1)
        lift = Matrix.Translation((-l * 0.18, 0, h * 0.62)) @ Matrix.Rotation(-opened * 1.3, 4, 'Y') @ Matrix.Translation((l * 0.18, 0, -h * 0.62))
        k.box((-l * 0.24, -w * 0.36, h * 0.5), (l * 0.46, w * 0.36, h * 0.85), h * 0.13, lift)
        k.box((l * 0.34, -w * 0.28, h * 0.85), (l * 0.44, w * 0.28, h * 1.05), h * 0.06, lift)
        for y in (-1, 1):
            k.box((-l * 0.28, min(y * w * 0.38, y * w * 0.47), h * 0.25), (-l * 0.06, max(y * w * 0.38, y * w * 0.47), h * 0.95), h * 0.07)
        k.rod((-l * 0.18, -w * 0.5, h * 0.62), (-l * 0.18, w * 0.5, h * 0.62), h * 0.14, 16)
        k.box((-l * 0.47, -w * 0.3, h * 0.25), (-l * 0.36, w * 0.3, h * 0.8), h * 0.1)
        for x, y in ((-0.43, -0.4), (-0.43, 0.4), (0.43, -0.4), (0.43, 0.4)):
            k.bolt((l * x, w * y, h * 0.3), h * 0.16)
    elif kind == 'HANDLE':
        l, h, r = s * length, s * 0.28 * width, s * 0.045
        c = h * 0.45
        left = [(-l / 2, 0, z * (h - c) / 3) for z in range(4)] + [(-l / 2 + c - c * math.cos(a), 0, h - c + c * math.sin(a)) for a in (math.pi / 2 * i / 8 for i in range(1, 9))]
        k.path(left + [(-x, y, z) for x, y, z in left[::-1]], r)
        for x in (-l / 2, l / 2):
            k.turn([(0, 0), (0, r * 2.3), (r * 0.5, r * 2.3), (r * 0.8, r * 2.0), (r * 1.1, r * 1.25), (r * 1.1, 0)], Matrix.Translation((x, 0, 0)), 32)
            for a in range(4):
                k.bolt((x + math.cos(a * math.pi / 2 + 0.78) * r * 1.72, math.sin(a * math.pi / 2 + 0.78) * r * 1.72, r * 0.62), r * 0.3)
    elif kind == 'PISTON':
        l, r = s * length, s * 0.065 * width
        out = l * (0.5 + 0.42 * opened)
        k.turn([(0, 0), (0, r * 0.9), (r * 0.25, r), (l * 0.44, r), (l * 0.44, r * 1.14), (l * 0.5, r * 1.14), (l * 0.505, r * 1.05), (l * 0.515, r * 0.62), (l * 0.515, 0)],
               Matrix.Translation((0, 0, r * 1.2)) @ Matrix.Rotation(math.pi / 2, 4, 'Y'), 40)
        k.rod((l * 0.4, 0, r * 1.2), (out, 0, r * 1.2), r * 0.5, 28)
        k.path([(l * 0.05, 0, r * 2.15), (l * 0.06, 0, r * 2.5), (l * 0.12, 0, r * 2.6), (l * 0.3, 0, r * 2.6), (l * 0.36, 0, r * 2.5), (l * 0.37, 0, r * 2.1)], r * 0.16, 12)
        for x in (-r * 0.9, out + r * 0.7):
            k.turn([(-r * 0.42, r * 0.42), (-r * 0.42, r * 0.95), (-r * 0.32, r * 1.05), (r * 0.32, r * 1.05), (r * 0.42, r * 0.95), (r * 0.42, r * 0.42)],
                   Matrix.Translation((x, 0, r * 1.2)) @ Matrix.Rotation(math.pi / 2, 4, 'X'), 32)
            k.rod((x, -r * 0.62, r * 1.2), (x, r * 0.62, r * 1.2), r * 0.36, 18)
    elif kind == 'CAP':
        r = s / 2
        k.turn([(0, r * 0.74), (0, r), (r * 0.07, r), (r * 0.1, r * 0.97), (r * 0.1, r * 0.76)], None, 72)
        k.turn([(0, 0), (0, r * 0.72), (r * 0.1, r * 0.72), (r * 0.15, r * 0.67), (r * 0.15, r * 0.5), (r * 0.09, r * 0.46), (r * 0.09, 0)], None, 72)
        k.box((-r * 0.43, -r * 0.085, r * 0.05), (r * 0.43, r * 0.085, r * 0.28), r * 0.04, Matrix.Rotation(opened * math.pi / 2, 4, 'Z'), 3)
        for i in range(max(3, count)):
            a = math.tau * (i + 0.5) / max(3, count)
            k.bolt((math.cos(a) * r * 0.87, math.sin(a) * r * 0.87, r * 0.1), r * 0.055)
        for i in range(16):
            k.box((r * 0.53, -r * 0.022, r * 0.14), (r * 0.64, r * 0.022, r * 0.175), r * 0.008, Matrix.Rotation(math.tau * i / 16, 4, 'Z'), 1)
    elif kind == 'WHEEL':
        r, w = s / 2, s * 0.3 * width
        up = Matrix.Translation((0, 0, r)) @ Matrix.Rotation(math.pi / 2, 4, 'X')
        ty = [(-w * 0.36, r * 0.6), (-w * 0.5, r * 0.68), (-w * 0.5, r * 0.84)] + [(-w * 0.5 + w * 0.2 * (1 - math.cos(a)), r * 0.84 + r * 0.13 * math.sin(a)) for a in (math.pi / 2 * i / 6 for i in range(1, 7))]
        tread = []
        for i in range(4):
            x = -w * 0.3 + w * 0.6 * (i + 0.5) / 4
            tread += [(x - w * 0.05, r * 0.985), (x - w * 0.04, r * 0.985), (x - w * 0.035, r * 0.955), (x + w * 0.035, r * 0.955), (x + w * 0.04, r * 0.985)]
        k.turn(ty + tread + [(-x, y) for x, y in ty[::-1]], up, 96)
        for sd in (1, -1):
            f = up @ Matrix.Rotation(0 if sd > 0 else math.pi, 4, 'X')
            k.turn([(0, 0), (0, r * 0.61), (w * 0.4, r * 0.61), (w * 0.44, r * 0.58), (w * 0.4, r * 0.54), (w * 0.18, r * 0.48), (w * 0.16, r * 0.3), (w * 0.3, r * 0.24), (w * 0.34, r * 0.2), (w * 0.34, 0)], f, 72)
            for i in range(max(3, count)):
                a = math.tau * i / max(3, count)
                k.bolt(f @ Vector((math.cos(a) * r * 0.39, math.sin(a) * r * 0.39, w * 0.17)), r * 0.05, f.to_3x3() @ Vector((0, 0, 1)))
    elif kind == 'SEAT':                                # looks along -x
        w, h = s * width, s * length
        k.box((-s * 0.48, -w * 0.42, s * 0.2), (s * 0.34, w * 0.42, s * 0.42), s * 0.075, None, 4)
        for y in (-1, 1):
            k.box((-s * 0.46, min(y * w * 0.36, y * w * 0.54), s * 0.22), (s * 0.3, max(y * w * 0.36, y * w * 0.54), s * 0.52), s * 0.06, None, 4)
            k.box((-s * 0.3, min(y * w * 0.57, y * w * 0.72), s * 0.66), (s * 0.3, max(y * w * 0.57, y * w * 0.72), s * 0.74), s * 0.03, None, 3)
            k.box((s * 0.12, min(y * w * 0.6, y * w * 0.68), s * 0.3), (s * 0.22, max(y * w * 0.6, y * w * 0.68), s * 0.68), s * 0.02)
        back = Matrix.Translation((s * 0.34, 0, s * 0.34)) @ Matrix.Rotation(0.24, 4, 'Y')
        k.box((-s * 0.09, -w * 0.4, 0), (s * 0.1, w * 0.4, h * 1.05), s * 0.07, back, 4, 0.94)
        for y in (-1, 1):
            k.box((-s * 0.17, min(y * w * 0.33, y * w * 0.5), s * 0.06), (s * 0.08, max(y * w * 0.33, y * w * 0.5), h * 0.86), s * 0.055, back, 4, 0.9)
        for i in range(3):
            k.box((-s * 0.118, -w * 0.28, h * (0.14 + 0.24 * i)), (-s * 0.06, w * 0.28, h * (0.33 + 0.24 * i)), s * 0.025, back, 3)
        k.box((-s * 0.13, -w * 0.24, h * 1.1), (s * 0.07, w * 0.24, h * 1.42), s * 0.06, back, 4)
        for y in (-0.12, 0.12):
            k.rod(back @ Vector((0, w * y, h * 1.0)), back @ Vector((0, w * y, h * 1.15)), s * 0.018, 12)
            k.path([back @ Vector((-s * 0.1, w * y * 1.1, h * 1.0)), back @ Vector((-s * 0.15, w * y * 1.1, h * 0.8)), back @ Vector((-s * 0.145, w * y * 1.0, h * 0.35)), Vector((s * 0.1, w * y * 0.9, s * 0.45))], s * 0.02, 8)
        k.box((-s * 0.3, -w * 0.28, s * 0.06), (s * 0.3, w * 0.28, s * 0.22), s * 0.02)
        for y in (-0.22, 0.22):
            k.box((-s * 0.45, w * y - s * 0.03, 0), (s * 0.42, w * y + s * 0.03, s * 0.07), s * 0.012)
    elif kind == 'STICK':
        h = s * length
        k.box((-s * 0.2, -s * 0.2, 0), (s * 0.2, s * 0.2, s * 0.05), s * 0.02)
        boot = [(s * 0.05, 0), (s * 0.05, s * 0.17)]
        for i in range(4):
            z = s * (0.07 + 0.045 * i)
            boot += [(z, s * (0.165 - 0.03 * i)), (z + s * 0.022, s * (0.13 - 0.027 * i))]
        k.turn(boot + [(s * 0.25, s * 0.03), (s * 0.25, 0)], None, 40)
        k.rod((0, 0, s * 0.2), (0, 0, h * 0.62), s * 0.03, 20)
        g = Matrix.Translation((0, 0, h * 0.55)) @ Matrix.Rotation(-0.12, 4, 'Y')
        k.turn([(0, 0), (0, s * 0.06), (s * 0.03, s * 0.075), (h * 0.16, s * 0.062), (h * 0.3, s * 0.072), (h * 0.42, s * 0.08), (h * 0.47, s * 0.055), (h * 0.47, 0)], g, 32)
        k.box((-s * 0.1, -s * 0.02, h * 0.27), (-s * 0.055, s * 0.02, h * 0.36), s * 0.012, g)
        for i in range(max(1, count)):
            a = math.tau * i / max(1, count)
            k.turn([(0, 0), (0, s * 0.02), (s * 0.02, s * 0.018), (s * 0.026, 0)], g @ Matrix.Translation((math.cos(a) * s * 0.028, math.sin(a) * s * 0.028, h * 0.465)), 16)
    elif kind == 'CONSOLE':                             # the pilot sits at +x
        w, d, h = s * width, s * 0.36 * length, s * 0.34
        k.box((-d * 0.5, -w / 2, 0), (d * 0.3, w / 2, h * 0.55), s * 0.025, None, 3)
        desk = Matrix.Translation((d * 0.3, 0, h * 0.5)) @ Matrix.Rotation(-0.0, 4, 'Y')
        k.box((-d * 0.1, -w * 0.48, 0), (d * 0.5, w * 0.48, h * 0.14), s * 0.018, desk, 3)
        face = Matrix.Translation((-d * 0.12, 0, h * 0.5)) @ Matrix.Rotation(-0.42, 4, 'Y')
        k.box((-s * 0.03, -w / 2, 0), (s * 0.012, w / 2, h * 0.86), s * 0.014, face, 3)
        n = max(1, count)
        for i in range(n):
            y0, y1 = -w / 2 + w * (i + 0.08) / n, -w / 2 + w * (i + 0.92) / n
            for lo, hi in (((s * 0.006, y0, h * 0.1), (s * 0.026, y1, h * 0.15)), ((s * 0.006, y0, h * 0.72), (s * 0.026, y1, h * 0.77)),
                           ((s * 0.006, y0, h * 0.1), (s * 0.026, y0 + s * 0.014, h * 0.77)), ((s * 0.006, y1 - s * 0.014, h * 0.1), (s * 0.026, y1, h * 0.77))):
                k.box(lo, hi, s * 0.003, face, 1)
            k.box((s * 0.008, y0 + s * 0.016, h * 0.16), (s * 0.016, y1 - s * 0.016, h * 0.71), s * 0.002, face, 1)
        for i in range(10):
            for j in range(3):
                y = -w * 0.4 + w * 0.5 * i / 9
                k.box((d * (0.02 + 0.13 * j), y - w * 0.018, h * 0.135), (d * (0.1 + 0.13 * j), y + w * 0.018, h * 0.175), s * 0.004, desk, 1)
        for i in range(3):
            k.turn([(h * 0.13, 0), (h * 0.13, s * 0.026), (h * 0.2, s * 0.022), (h * 0.24, s * 0.018), (h * 0.24, 0)], desk @ Matrix.Translation((d * 0.2, w * (0.2 + 0.1 * i), 0)), 20)
    elif kind == 'LIGHT':
        r = s * 0.3
        b = bmesh.new()
        bmesh.ops.create_uvsphere(b, u_segments=40, v_segments=20, radius=1)
        for v in b.verts:
            x = v.co.x
            v.co = Vector((x * s * (0.5 if x < 0 else 0.95) * length, v.co.y * r * width * (1 if x < 0 else 1 - 0.45 * x), max(v.co.z, -0.12) * r * 0.62))
        bmesh.ops.remove_doubles(b, verts=b.verts[:], dist=s * 1e-5)
        k._put(b)
        k.turn([(0, 0), (0, r * 0.66), (r * 0.5, r * 0.66), (r * 0.72, r * 0.6), (r * 0.72, r * 0.5), (r * 0.72, 0)], Matrix.Translation((-s * 0.06, 0, 0)), 36)
        lens = [(r * 0.6, 0), (r * 0.6, r * 0.5)] + [(r * 0.6 + r * 0.45 * math.sin(a), r * 0.5 * math.cos(a)) for a in (math.pi / 2 * i / 8 for i in range(1, 8))] + [(r * 1.05, 0)]
        k.turn(lens, Matrix.Translation((-s * 0.06, 0, 0)), 36)
    elif kind == 'GRILLE':
        r, t = s / 2, s * 0.05
        k.turn([(-t, r * 0.93), (-t, r), (t * 0.35, r * 1.1), (t * 0.55, r * 1.1), (t * 0.75, r * 1.05), (t * 0.55, r * 0.95), (t * 0.3, r * 0.93)], None, 96)
        n = max(2, count)
        pit = 2 * r * 0.93 / n
        for i in range(n):
            x = -r * 0.93 + pit * (i + 0.5)
            y = math.sqrt(max((r * 0.935) ** 2 - (abs(x) + pit * 0.2) ** 2, 0))
            if y < r * 0.1:
                continue
            a = math.radians(8 + 78 * opened)
            k.box((-pit * 0.52, -y, -t * 0.09), (pit * 0.52, y, t * 0.09), t * 0.05, Matrix.Translation((x, 0, 0)) @ Matrix.Rotation(-a, 4, 'Y'), 2)
            k.rod((x, -y, 0), (x, y, 0), t * 0.16, 12)
        k.box((-r * 0.94, -t * 0.28, -t * 0.95), (r * 0.94, t * 0.28, -t * 0.45), t * 0.06)
        for i in range(12):
            a = math.tau * (i + 0.5) / 12
            k.bolt((math.cos(a) * r * 1.02, math.sin(a) * r * 1.02, t * 0.62), t * 0.16)
    return k.bm


def fill(ob, p):
    bm = build(p["kind"], p["size"], p["length"], p["width"], p["count"], p["opened"])
    bm.to_mesh(ob.data)
    bm.free()
    me = ob.data
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=0.6)
    me.update()
    ob[KEY] = json.dumps(p)


def stored(ob):
    try:
        return json.loads(ob.get(KEY, ""))
    except (ValueError, TypeError, AttributeError):
        return None


def _frame(context):
    """Where a new part stands: the selected face, else the 3D cursor."""
    o = context.active_object
    if context.mode == 'EDIT_MESH' and o is not None:
        from .hs_tools import selection_frame
        got = selection_frame(o)
        bpy.ops.object.mode_set(mode='OBJECT')
        if got:
            return got[0].normalized()
    return context.scene.cursor.matrix.copy()


class MODPRO_OT_asset(bpy.types.Operator):
    """Add a functional part on the selected face or on the 3D cursor. With one picked already: change its values"""
    bl_idname = "modpro.asset"
    bl_label = "Functional Part"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Part", items=ITEMS)
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="0: what suits the part")
    length: FloatProperty(name="Length", default=1.0, min=0.1, max=10.0)
    width: FloatProperty(name="Width", default=1.0, min=0.1, max=10.0)
    count: IntProperty(name="Count", default=0, min=0, max=64, description="Knuckles, bolts, screens or slats (0: what suits the part)")
    opened: FloatProperty(name="Open", default=0.0, min=0.0, max=1.0, subtype='FACTOR', description="How far it is open or pulled out")

    @classmethod
    def description(cls, context, props):
        return next((t for k, _n, t in ITEMS if k == props.kind), cls.__doc__)

    def invoke(self, context, event):
        now = stored(context.active_object) if context.mode == 'OBJECT' else None
        if now and now["kind"] == self.kind and context.active_object.select_get():
            for k in ("size", "length", "width", "count", "opened"):
                setattr(self, k, now[k])
        return self.execute(context)

    def execute(self, context):
        s0, _l, _w, c0, _o = START[self.kind]
        o = context.active_object
        now = stored(o) if context.mode == 'OBJECT' else None
        p = {"kind": self.kind, "size": self.size or s0, "length": self.length, "width": self.width, "count": self.count or c0, "opened": self.opened}
        if now and now["kind"] == self.kind and o.select_get():
            fill(o, p)
            return {'FINISHED'}
        m = _frame(context)
        name = next(n for k, n, _t in ITEMS if k == self.kind)
        ob = bpy.data.objects.new(name, bpy.data.meshes.new(name))
        context.collection.objects.link(ob)
        ob.matrix_world = m
        fill(ob, p)
        for x in context.selected_objects:
            x.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {'FINISHED'}


def register():
    bpy.utils.register_class(MODPRO_OT_asset)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_asset)
