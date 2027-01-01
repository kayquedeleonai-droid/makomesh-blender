# Mako Mesh — Surface Grip: knurling, weaves, metal finishes and other fine relief as a material, with no geometry
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Surface Grip (Hard S): a fine pattern as bump and roughness on the selected faces, all procedural (no images).

Material: a copy of the one already on the faces plus ONE node group per pattern ("Mako Grip ...") and a Bump node.
Whatever was linked to the Principled node goes through the group, so taking the grip off is just linking it back:
running the tool again swaps the pattern instead of stacking it.

UVs: the faces get their own UV map at real scale (one UV unit = one scene unit). Flat faces are laid flat with no
stretch, walls that turn around an axis (cylinders, cones, rounded boxes) are unrolled by arc length and the pattern
is fitted to a whole number of repeats, and the bevels next to them carry on from their neighbour."""
import heapq
import math

import bpy
import numpy as np
from bpy.props import EnumProperty, FloatProperty

UV = "Mako Grip"
GROUP_VERSION = 1
MAX_UNROLL = 150000         # faces; above this only the quick box projection is used


# ------------------------------------------------------------------------------------------------ node building
class _B:
    """Small helper to write node maths inside a group. A value is a socket or a number."""

    def __init__(self, nt):
        self.nt = nt

    def node(self, kind, label=None, **props):
        n = self.nt.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        if label:
            n.name = n.label = label
        return n

    def put(self, sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            self.nt.links.new(v, sock)
        elif v is not None:
            sock.default_value = v

    def m(self, op, a, b=None, c=None, clamp=False, label=None):
        n = self.node('ShaderNodeMath', label, operation=op, use_clamp=clamp)
        for s, v in zip(n.inputs, (a, b, c)):
            self.put(s, v)
        return n.outputs[0]

    def v(self, op, a, b=None, scale=None, label=None):
        n = self.node('ShaderNodeVectorMath', label, operation=op)
        self.put(n.inputs[0], a)
        if b is not None:
            self.put(n.inputs[1], b)
        if scale is not None:
            self.put(n.inputs["Scale"], scale)
        return n.outputs["Value"] if op in {'LENGTH', 'DOT_PRODUCT', 'DISTANCE'} else n.outputs["Vector"]

    def xyz(self, v):
        n = self.node('ShaderNodeSeparateXYZ')
        self.put(n.inputs[0], v)
        return n.outputs[0], n.outputs[1]

    def vec(self, x=0.0, y=0.0, z=0.0):
        n = self.node('ShaderNodeCombineXYZ')
        for s, v in zip(n.inputs, (x, y, z)):
            self.put(s, v)
        return n.outputs[0]

    def fit(self, val, a, b, lo=0.0, hi=1.0, smooth=False, label=None):
        """a..b becomes lo..hi, clamped."""
        n = self.node('ShaderNodeMapRange', label, interpolation_type='SMOOTHSTEP' if smooth else 'LINEAR')
        for k, v in (("Value", val), ("From Min", a), ("From Max", b), ("To Min", lo), ("To Max", hi)):
            self.put(n.inputs[k], v)
        return n.outputs[0]

    def noise(self, vec, detail=2.0, rough=0.5, label=None, dims='2D'):
        n = self.node('ShaderNodeTexNoise', label, noise_dimensions=dims)
        self.put(n.inputs["Vector"], vec)
        n.inputs["Scale"].default_value = 1.0
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        return n.outputs[0]

    def random(self, vec, label=None):
        """Random numbers that stay the same inside one cell: (value, second value)."""
        n = self.node('ShaderNodeTexWhiteNoise', label, noise_dimensions='3D')
        self.put(n.inputs["Vector"], vec)
        return n.outputs["Value"], self.xyz(n.outputs["Color"])[1]

    def add(self, a, b):
        return self.m('ADD', a, b)

    def sub(self, a, b):
        return self.m('SUBTRACT', a, b)

    def mul(self, a, b):
        return self.m('MULTIPLY', a, b)

    def min(self, a, b):
        return self.m('MINIMUM', a, b)

    def max(self, a, b):
        return self.m('MAXIMUM', a, b)

    def saw(self, a):
        """0 on every whole number, 0.5 half way."""
        return self.m('PINGPONG', a, 0.5)

    def mix(self, f, a, b):
        return self.add(self.mul(a, self.sub(1.0, f)), self.mul(b, f))

    def hexcell(self, p, metric):
        """Distance to the nearest centre of a staggered grid (one unit apart). metric: 'ROUND' or 'HEX'."""
        out = []
        for off in (0.0, 0.5):
            q = self.v('MULTIPLY', p, (1.0, 1 / math.sqrt(3), 0.0))
            q = self.v('FRACTION', self.v('ADD', q, (off, off, 0.0)))
            q = self.v('MULTIPLY', self.v('SUBTRACT', q, (0.5, 0.5, 0.0)), (1.0, math.sqrt(3), 0.0))
            if metric == 'ROUND':
                out.append(self.v('LENGTH', q))
            else:
                a = self.v('ABSOLUTE', q)
                out.append(self.max(self.xyz(a)[0], self.v('DOT_PRODUCT', a, (0.5, math.sqrt(3) / 2, 0.0))))
        return self.m('MINIMUM', *out, label="Distance to Centre")


# Each pattern gets p (the position, one repeat = one unit) and gives a dict:
#   h      height 0..1
#   rough  what Roughness adds, times its value (left out: the grooves get rougher than the tips)
#   hole   1 inside an opening: goes dark and matte
#   grey / metal   fixed colour and metallic, only for carbon fibre
#   tangent        the grain's direction, for anisotropic reflections

def _knurl(b, p):
    x, y = b.xyz(p)
    k = b.mul(y, 0.5774)                                    # 30 degree helix, like a real knurling wheel
    d = b.min(b.saw(b.add(x, k)), b.saw(b.sub(x, k)))
    return dict(h=b.fit(d, 0.02, 0.44))


def _crosscut(b, p):
    x, y = b.xyz(p)
    d = b.min(b.saw(b.add(x, y)), b.saw(b.sub(x, y)))
    return dict(h=b.fit(d, 0.03, 0.17))


def _straight(b, p):
    d = b.saw(b.xyz(p)[0])
    return dict(h=b.fit(d, 0.06, 0.4))


def _dots(b, p):
    d = b.hexcell(p, 'ROUND')
    r = b.m('DIVIDE', d, 0.36)
    return dict(h=b.m('SQRT', b.m('SUBTRACT', 1.0, b.mul(r, r), clamp=True), label="Dome"))


def _studs(b, p):
    x, y = b.xyz(p)
    d = b.min(b.saw(x), b.saw(y))
    return dict(h=b.fit(d, 0.07, 0.4))


def _ribbed(b, p):
    d = b.saw(b.xyz(p)[1])
    return dict(h=b.fit(d, 0.1, 0.27, smooth=True))


def _golf(b, p):
    d = b.hexcell(p, 'ROUND')
    r = b.m('DIVIDE', d, 0.42)
    bowl = b.mul(r, r)
    return dict(h=b.m('SMOOTH_MIN', bowl, 1.0, 0.12, label="Dimple"), rough=b.fit(bowl, 0.0, 1.0, 0.4, 0.0))


def _twill(b, p):
    x, y = b.xyz(p)
    ix, iy = b.m('FLOOR', x), b.m('FLOOR', y)
    warp = b.m('LESS_THAN', b.m('FLOORED_MODULO', b.add(ix, iy), 4.0), 1.5, label="Warp on Top")
    fx, fy = b.saw(x), b.saw(y)
    along_w = b.mul(b.m('FLOORED_MODULO', b.add(ix, y), 4.0), 0.5)
    along_f = b.mul(b.sub(b.m('FLOORED_MODULO', b.add(x, iy), 4.0), 2.0), 0.5)
    across = b.fit(b.mix(warp, fy, fx), 0.0, 0.3, smooth=True, label="Tow Edge")
    arch = b.m('SINE', b.mul(b.mix(warp, along_f, along_w), math.pi), label="Tow Arch")
    fibre = b.saw(b.mul(b.mix(warp, y, x), 9.0))
    h = b.add(b.mul(across, 0.3), b.add(b.mul(arch, 0.65), b.mul(fibre, 0.1)))
    grey = b.mul(b.mix(warp, 0.016, 0.05), b.fit(across, 0.0, 1.0, 0.25, 1.0))
    return dict(h=h, rough=b.mix(warp, 0.5, 0.0), grey=grey, metal=0.0)


def _woven(b, p):
    x, y = b.xyz(p)
    over = b.mul(b.m('COSINE', b.mul(x, math.pi)), b.m('COSINE', b.mul(y, math.pi)))
    wires = []
    for c, s in ((x, 0.35), (y, -0.35)):
        r = b.m('DIVIDE', b.sub(0.5, b.saw(b.add(c, 0.5))), 0.31)
        prof = b.m('SQRT', b.m('SUBTRACT', 1.0, b.mul(r, r), clamp=True), label="Wire")
        wires.append(b.mul(prof, b.m('MULTIPLY_ADD', over, s, 0.65)))
    h = b.max(*wires)
    return dict(h=h, hole=b.fit(h, 0.02, 0.16, 1.0, 0.0), rough=0.0)


def _hexmesh(b, p):
    d = b.hexcell(p, 'HEX')
    return dict(h=b.fit(d, 0.36, 0.43, smooth=True), hole=b.fit(d, 0.35, 0.39, 1.0, 0.0), rough=0.0)


def _perforated(b, p):
    d = b.hexcell(p, 'ROUND')
    return dict(h=b.fit(d, 0.27, 0.35, smooth=True), hole=b.fit(d, 0.265, 0.295, 1.0, 0.0), rough=0.0)


def _tread(b, p):
    x, y = b.xyz(p)
    u, v = b.add(x, y), b.sub(x, y)
    odd = b.m('FLOORED_MODULO', b.add(b.m('FLOOR', u), b.m('FLOOR', v)), 2.0, label="Turn Every Other Bar")
    u, v = b.sub(b.m('FRACT', u), 0.5), b.sub(b.m('FRACT', v), 0.5)
    a, c = b.mix(odd, u, v), b.mix(odd, v, u)
    long = b.m('DIVIDE', a, 0.6)
    lens = b.sub(b.sub(1.0, b.mul(long, long)), b.m('DIVIDE', b.m('ABSOLUTE', c), 0.17))
    return dict(h=b.fit(lens, 0.0, 0.55, smooth=True))


def _brushed(b, p):
    x, y = b.xyz(p)
    a = b.noise(b.vec(b.mul(x, 0.018), b.mul(y, 2.2)), 3.0, 0.7, "Fine Grain")
    c = b.noise(b.vec(b.mul(x, 0.006), b.mul(y, 0.35)), 2.0, 0.5, "Wide Grain")
    h = b.add(b.mul(a, 0.75), b.mul(c, 0.25))
    return dict(h=h, rough=b.fit(h, 0.35, 0.65, -0.4, 1.0))


def _spun(b, p):
    x, y = b.xyz(p)
    r = b.v('LENGTH', b.vec(x, y))
    ang = b.m('ARCTAN2', y, x)
    # the angle goes around in a circle so the scratches have no seam
    n1 = b.noise(b.vec(b.m('COSINE', ang), b.m('SINE', ang), b.mul(r, 1.6)), 3.0, 0.7, "Fine Grain", '3D')
    n2 = b.noise(b.vec(0.0, 0.0, b.mul(r, 0.3)), 2.0, 0.5, "Wide Grain", '3D')
    h = b.add(b.mul(n1, 0.7), b.mul(n2, 0.3))
    return dict(h=h, rough=b.fit(h, 0.35, 0.65, -0.4, 1.0), angle=ang)


def _blasted(b, p):
    n = b.noise(p, 2.0, 0.6, "Bead Marks")
    return dict(h=b.fit(n, 0.25, 0.75, smooth=True), rough=1.0)


def _cast(b, p):
    big = b.noise(b.v('SCALE', p, scale=0.35), 2.0, 0.5, "Lumps")
    fine = b.noise(b.v('SCALE', p, scale=1.7), 3.0, 0.65, "Sand Grain")
    pits = b.fit(b.noise(b.v('SCALE', p, scale=0.8), 0.0, 0.5, "Pits"), 0.2, 0.34, smooth=True)
    h = b.mul(b.add(b.mul(big, 0.55), b.mul(fine, 0.45)), b.fit(pits, 0.0, 1.0, 0.6, 1.0))
    return dict(h=h, rough=b.fit(h, 0.3, 0.6, 1.0, 0.5))


def _machined(b, p):
    x, y = b.xyz(p)
    fy = b.sub(b.m('FRACT', y), 0.5)
    lane = b.random(b.vec(b.m('FLOOR', y), 3.0), "Each Pass")[0]
    arc = b.m('SQRT', b.sub(0.42, b.mul(fy, fy)), label="Cutter Arc")
    marks = b.saw(b.mul(b.add(b.sub(x, arc), lane), 7.0))
    edge = b.fit(b.saw(y), 0.0, 0.05, smooth=True, label="Pass Edge")
    h = b.mul(b.add(b.mul(marks, 0.7), b.mul(lane, 0.2)), edge)
    return dict(h=h, rough=b.add(b.sub(0.5, marks), b.mul(lane, 0.6)))


def _panels(b, p):
    x, y = b.xyz(b.v('MULTIPLY', p, (1.0, 1.5, 1.0)))
    row = b.random(b.vec(0.0, b.m('FLOOR', y), 5.0), "Shift Each Row")[0]
    q = b.vec(b.add(x, b.mul(b.m('FLOOR', b.mul(row, 4.0)), 0.25)), y)
    dist, tones, split = [], [], None
    for i, (step, keep) in enumerate(((1.0, 0.0), (0.5, 0.62), (0.25, 0.5))):
        cell = b.v('SCALE', q, scale=1 / step)
        x, y = b.xyz(cell)
        dx, dy = b.mul(b.saw(x), step), b.mul(b.saw(y), step / 1.5)
        if split is None:                                   # the big panels: always there
            d = b.min(dx, dy)
        else:                                               # cut some of the panels of the size above
            on = b.mul(b.m('LESS_THAN', rnd[0], keep), split)
            way = rnd[1]
            sx, sy = b.mul(on, b.m('LESS_THAN', way, 0.72)), b.mul(on, b.m('GREATER_THAN', way, 0.28))
            d = b.min(b.add(dx, b.sub(1.0, sx)), b.add(dy, b.sub(1.0, sy)))
            split = b.mul(sx, sy)
        dist.append(d)
        split = 1.0 if split is None else split
        if i < 2:
            rnd = b.random(b.v('ADD', b.v('FLOOR', cell), (0.0, 0.0, 7.0 * i + 1.0)), "Panel Size %d" % (i + 1))
            tones.append(rnd[1])
    d = b.min(b.min(dist[0], dist[1]), dist[2])
    line = b.fit(d, 0.007, 0.016, smooth=True, label="Panel Line")
    return dict(h=line, rough=b.mix(line, 1.0, b.mul(b.sub(tones[0], 0.4), 0.7)),
                hole=b.sub(1.0, line))


def _vents(b, p):
    x, y = b.xyz(p)
    col = b.m('FLOOR', x)
    y = b.add(y, b.mul(b.m('FLOORED_MODULO', col, 2.0), 0.5))               # every other column half a block down
    fx = b.m('ABSOLUTE', b.sub(b.m('FRACT', x), 0.5))
    fy = b.m('FRACT', y)
    slot = b.m('ABSOLUTE', b.sub(b.m('FRACT', b.mul(fy, 6.0)), 0.5))         # six rows, the last two left plain
    end = b.m('SUBTRACT', b.mul(fx, 6.0), 1.7)                              # a round-ended slot, in units of one row
    d = b.v('LENGTH', b.vec(b.max(end, 0.0), slot))
    d = b.add(d, b.m('GREATER_THAN', fy, 4 / 6))
    return dict(h=b.fit(d, 0.17, 0.29, smooth=True), hole=b.fit(d, 0.17, 0.22, 1.0, 0.0), rough=0.0)


def _circuit(b, p):
    x, y = b.xyz(p)
    ix, iy = b.m('FLOOR', x), b.m('FLOOR', y)
    qx, qy = b.sub(b.m('FRACT', x), 0.5), b.sub(b.m('FRACT', y), 0.5)
    # a track leaves the cell through a side when that side's random number says so: both neighbours agree
    side = b.random(b.vec(b.m('ROUND', x), iy, 1.0), "Tracks Across")[0]
    updn = b.random(b.vec(ix, b.m('ROUND', y), 2.0), "Tracks Up")[0]
    da = b.add(b.m('ABSOLUTE', qy), b.m('GREATER_THAN', side, 0.55))
    du = b.add(b.m('ABSOLUTE', qx), b.m('GREATER_THAN', updn, 0.45))
    pad = b.random(b.vec(ix, iy, 3.0), "Pads")[0]
    c = b.v('LENGTH', b.vec(qx, qy))
    track = b.fit(b.min(b.min(da, du), c), 0.09, 0.14, 1.0, 0.0, smooth=True, label="Track")
    on = b.m('LESS_THAN', pad, 0.4)
    disc = b.mul(b.fit(c, 0.27, 0.32, 1.0, 0.0, smooth=True), on)
    via = b.mul(b.fit(c, 0.1, 0.15, 1.0, 0.0, smooth=True), on)
    h = b.mul(b.max(track, disc), b.sub(1.0, via))
    return dict(h=h, rough=b.sub(1.0, h))


class _P:
    """One pattern: how it is built and its sensible numbers."""

    def __init__(self, label, tip, build, auto=1.0, depth=1.0, period=(1, 1), finish=False, aniso=0.0, coat=0.0):
        self.label, self.tip, self.build = label, tip, build
        self.auto = auto            # automatic size, times 1/80 of the part
        self.depth = depth          # relief at Depth 1, times Size
        self.period = period        # whole repeats along u and v, 0 where there is none
        self.finish = finish        # a metal finish: metal is the default when the part has no material
        self.aniso, self.coat = aniso, coat


R3 = math.sqrt(3)
PATTERNS = {
    'KNURL': _P("Diamond Knurl", "Pointed diamonds from two crossed helixes: the classic tool grip", _knurl, 2.6, 0.8,
                (1, R3)),
    'CROSSCUT': _P("Cross-Cut Knurl", "Flat-topped diamonds cut by narrow crossed grooves", _crosscut, 4.0, 0.35),
    'LINES': _P("Straight Knurl", "Fine ridges along the axis, like a knob", _straight, 2.2, 0.8, (1, 0)),
    'DOTS': _P("Rubber Dots", "Round domes in staggered rows, like a moulded rubber grip", _dots, 3.2, 0.6, (1, R3)),
    'STUDS': _P("Pyramid Studs", "Square pyramids in rows, like a rubber sole or a checkered stock", _studs, 3.4, 0.7),
    'RIBBED': _P("Ribbed", "Wide flat ribs around the part, like a hose or a handle", _ribbed, 4.0, 0.5, (0, 1)),
    'GOLF': _P("Golf Dimples", "Shallow round dimples packed close together", _golf, 5.0, 0.3, (1, R3)),
    'TWILL': _P("Carbon Fibre Twill", "2x2 twill under clear coat. Sets a dark base colour", _twill, 2.2, 0.3, (4, 4),
                coat=1.0),
    'WOVEN': _P("Woven Mesh", "Round wires over and under, with dark gaps", _woven, 3.0, 0.8, (2, 2)),
    'HEXMESH': _P("Hex Mesh", "Thin honeycomb walls with dark cells", _hexmesh, 4.0, 0.6, (1, R3)),
    'PERFORATED': _P("Perforated", "Round punched holes in staggered rows", _perforated, 3.6, 0.6, (1, R3)),
    'TREAD': _P("Tread Plate", "Raised bars that turn every other one: diamond plate flooring", _tread, 7.0, 0.2),
    'BRUSHED': _P("Brushed", "Fine straight scratches, along the width of the part", _brushed, 0.8, 0.18, (0, 0), True,
                  0.7),
    'SPUN': _P("Radial Brushed", "Scratches in circles around the middle of each flat face, and around the walls",
               _spun, 0.8, 0.25, (0, 0), True, 0.65),
    'BLASTED': _P("Bead-Blasted", "Even satin grain, like blasted aluminium", _blasted, 0.5, 0.25, (0, 0), True),
    'CAST': _P("Cast Metal", "Lumpy, grainy skin with a few pits, like a sand casting", _cast, 1.5, 0.5, (0, 0), True),
    'MACHINED': _P("Machined Passes", "Rows of curved cutter marks left by a mill", _machined, 9.0, 0.04, (0, 1), True,
                   0.3),
    'PANELS': _P("Panel Lines", "Thin lines that split the surface into panels of random sizes", _panels, 26.0, 0.02,
                 (1, 2 / 3)),
    'VENTS': _P("Micro Vents", "Small blocks of slots in staggered columns", _vents, 9.0, 0.08, (2, 1)),
    'CIRCUIT': _P("Circuit Lines", "Raised tracks that branch at random and end in pads", _circuit, 5.0, 0.18),
}


def _items():
    out = []
    for head, ids in (("Grip", ('KNURL', 'CROSSCUT', 'LINES', 'DOTS', 'STUDS', 'RIBBED', 'GOLF')),
                      ("Structure", ('TWILL', 'WOVEN', 'HEXMESH', 'PERFORATED', 'TREAD')),
                      ("Metal Finish", ('BRUSHED', 'SPUN', 'BLASTED', 'CAST', 'MACHINED')),
                      ("Sci-Fi", ('PANELS', 'VENTS', 'CIRCUIT'))):
        out.append(("", head, ""))
        out += [(i, PATTERNS[i].label, PATTERNS[i].tip) for i in ids]
    return out


KINDS = _items()

_IN = (("Color", 'NodeSocketColor', (0.8, 0.8, 0.8, 1.0)), ("Metallic", 'NodeSocketFloat', 0.0),
       ("Base Roughness", 'NodeSocketFloat', 0.5), ("Size", 'NodeSocketFloat', 0.02), ("Depth", 'NodeSocketFloat', 0.5),
       ("Roughness", 'NodeSocketFloat', 0.2), ("Rotation", 'NodeSocketFloat', 0.0))


def _layout(nt):
    """Columns from the links, so the group reads left to right when opened."""
    level = {}

    def depth(n):
        if n.name not in level:
            level[n.name] = 0
            level[n.name] = max([depth(k.from_node) + 1 for s in n.inputs for k in s.links], default=0)
        return level[n.name]
    rows = {}
    for n in nt.nodes:
        d = depth(n)
        rows[d] = rows.get(d, 0) + 1
        n.location = (d * 190, -rows[d] * 190)


def pattern_group(kind):
    """The node group of a pattern, made once per file."""
    pat = PATTERNS[kind]
    for g in bpy.data.node_groups:
        if g.library is None and g.get("mako_grip") == kind and g.get("mako_version") == GROUP_VERSION:
            return g
    nt = bpy.data.node_groups.new(f"Mako Grip {pat.label}", 'ShaderNodeTree')
    nt["mako_grip"], nt["mako_version"] = kind, GROUP_VERSION
    for name, typ, val in _IN:
        s = nt.interface.new_socket(name, in_out='INPUT', socket_type=typ)
        s.default_value = val
        if name == "Rotation":
            s.subtype = 'ANGLE'
        elif name == "Size":
            s.subtype = 'DISTANCE'
            s.min_value = 1e-6
        elif name != "Color":
            s.subtype, s.min_value, s.max_value = 'FACTOR', 0.0, 2.0 if name == "Depth" else 1.0
    for name, typ in (("Color", 'NodeSocketColor'), ("Metallic", 'NodeSocketFloat'), ("Roughness", 'NodeSocketFloat'),
                      ("Height", 'NodeSocketFloat'), ("Distance", 'NodeSocketFloat'), ("Tangent", 'NodeSocketVector')):
        if name != "Tangent" or pat.aniso:
            nt.interface.new_socket(name, in_out='OUTPUT', socket_type=typ)
    b = _B(nt)
    gi, go = b.node('NodeGroupInput').outputs, b.node('NodeGroupOutput').inputs
    uv = b.node('ShaderNodeUVMap', "Grip UV", uv_map=UV)
    p = b.v('SCALE', uv.outputs[0], scale=b.m('DIVIDE', 1.0, gi["Size"]), label="Size")
    rot = b.node('ShaderNodeVectorRotate', "Rotation", rotation_type='Z_AXIS')
    b.put(rot.inputs["Vector"], p)
    b.put(rot.inputs["Angle"], gi["Rotation"])
    got = pat.build(b, rot.outputs[0])
    hole = got.get("hole")
    lit = b.m('SUBTRACT', 1.0, hole, label="Dark Openings") if hole is not None else None

    color, metal = gi["Color"], gi["Metallic"]
    if "grey" in got:
        color, metal = b.vec(got["grey"], got["grey"], got["grey"]), got["metal"]
    elif lit is not None:
        color = b.v('SCALE', color, scale=b.fit(lit, 0.0, 1.0, 0.03, 1.0))
        metal = b.mul(metal, lit)
    b.put(go["Color"], color)
    b.put(go["Metallic"], metal)
    delta = got["rough"] if "rough" in got else b.sub(1.0, got["h"])
    if "grey" in got:
        rough = b.m('MULTIPLY_ADD', gi["Roughness"], delta, 0.3, clamp=True)
    else:
        rough = b.m('MULTIPLY_ADD', gi["Roughness"], delta, gi["Base Roughness"], clamp=True, label="Roughness")
    if hole is not None:
        rough = b.max(rough, b.mul(hole, 0.85))
    b.put(go["Roughness"], b.max(rough, 0.04))
    b.put(go["Height"], got["h"])
    b.put(go["Distance"], b.mul(b.mul(gi["Size"], gi["Depth"]), pat.depth))
    if pat.aniso:
        tan = b.node('ShaderNodeTangent', "Grain Direction", direction_type='UV_MAP', uv_map=UV).outputs[0]
        nor = b.node('ShaderNodeNewGeometry').outputs["Normal"]
        ang = b.m('MULTIPLY', gi["Rotation"], -1.0)
        if "angle" in got:                                  # around the circle, not away from the middle
            ang = b.add(b.add(got["angle"], math.pi / 2), ang)
        turn = b.node('ShaderNodeVectorRotate', "Turn Grain", rotation_type='AXIS_ANGLE')
        for k, val in (("Vector", tan), ("Axis", nor), ("Angle", ang)):
            b.put(turn.inputs[k], val)
        b.put(go["Tangent"], turn.outputs[0])
    _layout(nt)
    return nt


# ------------------------------------------------------------------------------------------------ material
def _base(mat):
    if mat is not None and bpy.app.version < (5, 0, 0) and not mat.use_nodes:
        return None                                         # only a viewport colour (every material has nodes from 5.0)
    if mat is not None and mat.node_tree:
        found = [n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED']
        for n in found:
            if n.outputs[0].links:
                return n
        return found[0] if found else None
    return None


def _grip_node(mat):
    if mat is not None and mat.node_tree:
        for n in mat.node_tree.nodes:
            if n.type == 'GROUP' and n.node_tree is not None and n.node_tree.get("mako_grip"):
                return n
    return None


def is_grip(mat):
    return _grip_node(mat) is not None or _old_grip(mat)


def _old_grip(mat):
    return mat is not None and mat.node_tree is not None and \
        any(n.type == 'UVMAP' and n.uv_map == UV for n in mat.node_tree.nodes)


def _strip(mat):
    """Take the grip out of a material: what came in goes back to the Principled node."""
    nt = mat.node_tree
    while True:
        g = _grip_node(mat)
        if g is None:
            break
        for out, inp in (("Color", "Color"), ("Metallic", "Metallic"), ("Roughness", "Base Roughness")):
            src = g.inputs[inp].links[0].from_socket if g.inputs[inp].links else None
            for to in [k.to_socket for k in g.outputs[out].links]:
                if src is not None:
                    nt.links.new(src, to)
        bumps = {k.to_node for k in g.outputs["Height"].links if k.to_node.type == 'BUMP'}
        for bu in bumps:
            if bu.inputs["Normal"].links:
                src = bu.inputs["Normal"].links[0].from_socket
                for to in [k.to_socket for k in bu.outputs[0].links]:
                    nt.links.new(src, to)
            nt.nodes.remove(bu)
        nt.nodes.remove(g)
    bsdf = _base(mat)
    for k in ("Anisotropic", "Coat Weight", "Coat Roughness"):
        key = "mako_grip " + k
        if key in mat:
            if bsdf is not None and k in bsdf.inputs:
                bsdf.inputs[k].default_value = mat[key]
            del mat[key]
    if _old_grip(mat):                                      # the first version: loose nodes after its UV Map node
        todo = [n for n in nt.nodes if n.type == 'UVMAP' and n.uv_map == UV]
        gone = []
        while todo:
            n = todo.pop()
            if n in gone or n.type not in {'UVMAP', 'MAPPING', 'SEPXYZ', 'MATH', 'TEX_VORONOI', 'MAP_RANGE', 'BUMP'}:
                continue
            gone.append(n)
            todo += [k.to_node for s in n.outputs for k in s.links]
        for n in gone:
            if n.type == 'BUMP' and n.inputs["Normal"].links:
                src = n.inputs["Normal"].links[0].from_socket
                for to in [k.to_socket for k in n.outputs[0].links]:
                    nt.links.new(src, to)
        for n in gone:
            nt.nodes.remove(n)


def make_material(kind, size, depth, rough, src=None, rotation=0.0):
    """A copy of src (or a new material) with the grip on its Principled node. size is in scene units."""
    pat = PATTERNS[kind]
    if src is not None and _base(src) is not None:
        mat = src.copy()
        origin = src.get("mako_grip_source") or src.name
        _strip(mat)
    else:
        mat = bpy.data.materials.new("Grip")
        origin = src.name if src is not None else ""
        if not mat.node_tree:
            mat.use_nodes = True
    nt = mat.node_tree
    bsdf = _base(mat)
    if bsdf is None:
        nt.nodes.clear()
        bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
        out = nt.nodes.new('ShaderNodeOutputMaterial')
        out.location = (300, 0)
        nt.links.new(bsdf.outputs[0], out.inputs[0])
    if src is None or _base(src) is None:
        bsdf.inputs["Roughness"].default_value = 0.35 if pat.finish else 0.45
        bsdf.inputs["Metallic"].default_value = 1.0 if pat.finish else 0.0
        col = tuple(src.diffuse_color) if src is not None else ((0.6, 0.61, 0.63, 1.0) if pat.finish else
                                                                (0.5, 0.5, 0.5, 1.0))
        bsdf.inputs["Base Color"].default_value = col
        mat.diffuse_color = col
    mat.name = f"Grip {pat.label}"
    mat["mako_grip_source"] = origin

    x, y = bsdf.location
    g = nt.nodes.new('ShaderNodeGroup')
    g.node_tree = pattern_group(kind)
    g.name = g.label = f"Grip {pat.label}"
    g.width = 200
    g.location = (x - 480, y - 320)
    for k, val in (("Size", size), ("Depth", depth), ("Roughness", rough), ("Rotation", rotation)):
        g.inputs[k].default_value = val
    for to, out, inp in (("Base Color", "Color", "Color"), ("Metallic", "Metallic", "Metallic"),
                         ("Roughness", "Roughness", "Base Roughness")):
        s = bsdf.inputs[to]
        g.inputs[inp].default_value = s.default_value
        if s.links:
            nt.links.new(s.links[0].from_socket, g.inputs[inp])
        nt.links.new(g.outputs[out], s)
    bump = nt.nodes.new('ShaderNodeBump')
    bump.name = bump.label = "Grip Bump"
    bump.location = (x - 220, y - 420)
    bump.inputs["Strength"].default_value = 1.0
    if bsdf.inputs["Normal"].links:
        nt.links.new(bsdf.inputs["Normal"].links[0].from_socket, bump.inputs["Normal"])
    nt.links.new(g.outputs["Height"], bump.inputs["Height"])
    nt.links.new(g.outputs["Distance"], bump.inputs["Distance"])
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])

    def extra(name, val):
        s = bsdf.inputs.get(name)
        if s is not None and not s.links:
            mat["mako_grip " + name] = s.default_value
            s.default_value = val
    if pat.aniso:
        extra("Anisotropic", pat.aniso)
        t = bsdf.inputs.get("Tangent")
        if t is not None and not t.links:
            nt.links.new(g.outputs["Tangent"], t)
    if pat.coat:
        extra("Coat Weight", pat.coat)
        extra("Coat Roughness", 0.06)
    return mat


# ------------------------------------------------------------------------------------------------ UVs
def _unit(v):
    n = math.sqrt(float(v @ v))
    return v / n if n > 1e-12 else v


def _frame(n):
    """Right-handed axes on a face, Z (or Y on a floor) pointing up: no mirrored patterns."""
    up = np.array((0.0, 1.0, 0.0)) if abs(n[2]) > 0.9 else np.array((0.0, 0.0, 1.0))
    u = _unit(np.cross(up, n))
    return u, np.cross(n, u)


class _Unroll:
    """Lays the chosen faces out flat. Coordinates include the object's scale, so sizes are real."""

    def __init__(self, me, faces, scale):
        self.co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", self.co)
        self.co = self.co.reshape(-1, 3).astype(np.float64) * np.array(scale)
        nl = len(me.loops)
        lv, le = np.empty(nl, np.int32), np.empty(nl, np.int32)
        me.loops.foreach_get("vertex_index", lv)
        me.loops.foreach_get("edge_index", le)
        st, ct = np.empty(len(me.polygons), np.int32), np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("loop_start", st)
        me.polygons.foreach_get("loop_total", ct)
        faces = np.asarray(faces)
        self.st, self.ct = st[faces], ct[faces]
        self.nf = len(faces)
        # loops of the chosen faces, one after another
        self.off = np.concatenate(([0], np.cumsum(self.ct)))
        which = np.repeat(np.arange(self.nf), self.ct)
        local = np.arange(self.off[-1]) - self.off[which]
        self.loops = self.st[which] + local
        nxt = self.st[which] + (local + 1) % self.ct[which]
        self.lv = lv[self.loops]
        self.lf = which
        p = self.co[self.lv]
        cen = np.add.reduceat(p, self.off[:-1]) / self.ct[:, None]
        q = self.co[lv[nxt]]
        cr = np.cross(p - cen[which], q - cen[which])
        nn = np.add.reduceat(cr, self.off[:-1])
        ln = np.linalg.norm(nn, axis=1)
        self.area = ln / 2
        self.n = nn / np.maximum(ln, 1e-20)[:, None]
        if scale[0] * scale[1] * scale[2] < 0:
            self.n = -self.n
        self.c = cen
        self.uv = np.zeros((len(self.loops), 2))
        # neighbours: edges shared by two chosen faces
        e = le[self.loops]
        order = np.argsort(e, kind='stable')
        es = e[order]
        same = np.nonzero(es[1:] == es[:-1])[0]
        count = np.bincount(es) if len(es) else np.zeros(0, int)
        same = same[count[es[same]] == 2]
        self.pairs = [(int(which[order[i]]), int(which[order[i + 1]]), int(order[i]), int(order[i + 1])) for i in same]
        self.adj = [[] for _ in range(self.nf)]
        for f, g, lf, lg in self.pairs:
            if f != g:
                self.adj[f].append((g, lf))
                self.adj[g].append((f, lg))

    def rng(self, f):
        return slice(self.off[f], self.off[f + 1])

    def verts(self, f):
        return self.lv[self.rng(f)]

    def project(self, f, frame):
        u, v = frame
        p = self.co[self.verts(f)]
        self.uv[self.rng(f), 0] = p @ u
        self.uv[self.rng(f), 1] = p @ v

    def box(self, fs):
        for f in fs:
            n = self.n[f]
            ax = int(np.argmax(np.abs(n)))
            self.project(f, _frame(np.eye(3)[ax] * (1.0 if n[ax] >= 0 else -1.0)))

    def flood(self, start, ok, done):
        out, todo = [], [start]
        done.add(start)
        while todo:
            f = todo.pop()
            out.append(f)
            for g, _l in self.adj[f]:
                if g not in done and ok(f, g):
                    done.add(g)
                    todo.append(g)
        return out

    # ---- walls that turn around an axis
    def belts(self, region, patch):
        """[(faces, axis, slope)] of the walls in a smooth region, largest first."""
        inside = set(region)
        votes = []
        for f in region:
            for g, lf in self.adj[f]:
                if g > f and g in inside:
                    dot = float(self.n[f] @ self.n[g])
                    if dot < 0.99999:
                        d = np.cross(self.n[f], self.n[g])
                        votes.append((math.acos(max(-1.0, min(1.0, dot))) * math.sqrt(min(self.area[f], self.area[g])),
                                      _unit(d)))
        votes.sort(key=lambda t: -t[0])
        axes = [np.array(a) for a in ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))]
        fs = np.array(region)
        nn, w = self.n[fs], self.area[fs]
        mean = (nn * w[:, None]).sum(0) / max(w.sum(), 1e-20)
        axes.append(np.linalg.eigh(((nn - mean) * w[:, None]).T @ (nn - mean))[1][:, 0])
        for _w, a in votes[:200]:
            if len(axes) >= 9:
                break
            if all(abs(float(a @ b)) < 0.9998 for b in axes):
                axes.append(a)
        total = self.area[fs].sum()
        found = []
        for rank, a in enumerate(axes):
            k = int(np.argmax(np.abs(a)))
            a = a if a[k] > 0 else -a
            s = self.n @ a
            done = set()
            for f in region:
                if f in done or abs(s[f]) > 0.95:
                    continue
                c0 = s[f]
                comp = self.flood(f, lambda p, q: q in inside and abs(s[q] - c0) < 0.02, done)
                if len({patch[i] for i in comp}) < 3:
                    continue
                area = float(self.area[comp].sum())
                # it must really turn: the normals around the axis span more than a right angle or so
                if area < 0.12 * total or len(comp) < 3:
                    continue
                m = (self.n[comp] * self.area[comp][:, None]).sum(0) / area
                m = m - a * float(m @ a)
                turn = 1 - math.sqrt(float(m @ m)) / math.sqrt(max(1e-9, 1 - c0 * c0))
                if turn < 0.03:
                    continue
                found.append((area * (1.05 if rank == 0 else 1.0), comp, a, float(np.average(s[comp],
                                                                                 weights=self.area[comp]))))
        found.sort(key=lambda t: -t[0])
        return found

    def unroll_belt(self, comp, a, slope):
        """Arc length around the axis, height along it. Returns False when the wall is not round enough (cones)."""
        inside = set(comp)
        flatten = math.sqrt(max(1e-9, 1 - slope * slope))
        tang = {f: _unit(np.cross(a, self.n[f])) for f in comp}
        if abs(slope) > 0.02:
            # a cone: fit the centre from the normals, then go by angle at the mean radius
            ref = _unit(np.cross(a, self.n[comp[0]]))
            ref2 = np.cross(a, ref)
            P = np.array([[float(self.c[f] @ ref), float(self.c[f] @ ref2)] for f in comp])
            V = np.concatenate([self.co[self.verts(f)] for f in comp])
            h = V @ a
            x, y = V @ ref, V @ ref2
            # x^2 + y^2 = (k h + r)^2 around (cx, cy): linear in the unknowns
            A = np.stack([2 * x, 2 * y, h * h, h, np.ones(len(h))], 1)
            sol = np.linalg.lstsq(A, x * x + y * y, rcond=None)[0]
            cx, cy = sol[0], sol[1]
            r = np.hypot(x - cx, y - cy)
            fit = np.polyfit(h, r, 1)
            rm = float(np.mean(r))
            if rm < 1e-9 or np.max(np.abs(np.polyval(fit, h) - r)) > 0.05 * max(rm, float(r.max())):
                return False
            fa = {f: math.atan2(P[i][1] - cy, P[i][0] - cx) for i, f in enumerate(comp)}
            rad = float(np.average([math.hypot(*(P[i] - (cx, cy))) for i in range(len(comp))],
                                   weights=self.area[comp]))
        start = min(comp, key=lambda f: (round(float(self.n[f][1]), 3), f))           # the front face, seam behind
        mid = {start: 0.0}
        heap = [(0.0, start, None)]
        done = {}
        while heap:
            _d, f, link = heapq.heappop(heap)
            if f in done:
                continue
            p = self.co[self.verts(f)]
            if abs(slope) > 0.02:
                base = 0.0 if link is None else mid[link[0]] + (fa[f] - fa[link[0]] + math.pi) % (2 * math.pi) - math.pi
                mid[f] = base
                ang = np.arctan2(p @ ref2 - cy, p @ ref - cx)
                rr = np.hypot(p @ ref2 - cy, p @ ref - cx)
                da = (ang - fa[f] + math.pi) % (2 * math.pi) - math.pi
                da[rr < 1e-5 * rm] = 0.0
                u = (base + da) * rad
                key = abs(base) * rad
            else:
                u = p @ tang[f]
                if link is None:
                    u = u - float(self.c[f] @ tang[f])
                else:
                    g, lg = link
                    u = u + self.uv[lg, 0] - float(self.co[self.lv[lg]] @ tang[f])
                key = abs(float(np.mean(u)))
            done[f] = True
            self.uv[self.rng(f), 0] = u
            self.uv[self.rng(f), 1] = (p @ a) / flatten
            for g, lf in self.adj[f]:
                if g in inside and g not in done:
                    heapq.heappush(heap, (key, g, (f, lf)))
        return True

    def seam(self, comp):
        """(length around, u of the seam) when the wall closes on itself, else None."""
        inside = set(comp)
        gaps, at = [], []
        for f, g, lf, lg in self.pairs:
            if f in inside and g in inside:
                w = self.lv[lf]
                k = np.nonzero(self.verts(g) == w)[0]
                if len(k):
                    a, b = self.uv[lf, 0], self.uv[self.off[g] + k[0], 0]
                    if abs(a - b) > 1e-4 * (abs(a) + abs(b) + 1e-9) + 1e-7:
                        gaps.append(abs(a - b))
                        at.append(min(a, b))
        if not gaps:
            return None
        return float(np.median(gaps)), float(np.median(at))

    # ---- everything else carries on from a neighbour, hinged on the shared edge
    def hinge(self, p, f, lp):
        a = self.lv[lp]
        rp = self.rng(p)
        k = lp - self.off[p]
        lq = self.off[p] + (k + 1) % self.ct[p]
        b = self.lv[lq]
        e3 = self.co[b] - self.co[a]
        ln = math.sqrt(float(e3 @ e3))
        e2 = self.uv[lq] - self.uv[lp]
        l2 = math.hypot(*e2)
        if ln < 1e-12 or l2 < 1e-12:
            return False
        e3, e2 = e3 / ln, e2 / l2
        q3 = np.cross(e3, self.n[f])
        if float((self.c[f] - self.co[a]) @ q3) < 0:
            q3 = -q3
        q2 = np.array((-e2[1], e2[0]))
        if float((self.uv[rp].mean(0) - self.uv[lp]) @ q2) > 0:
            q2 = -q2
        d = self.co[self.verts(f)] - self.co[a]
        self.uv[self.rng(f)] = self.uv[lp] + np.outer(d @ e3, e2) + np.outer(d @ q3, q2)
        return True

    def run(self, size, period, angle, spun):
        """All the UVs. period (u, v) in scene units or 0; angle = the pattern's rotation."""
        cosflat, cossmooth = math.cos(math.radians(0.6)), math.cos(math.radians(50))
        quarter = angle / (math.pi / 2)
        snap = 0.0
        if abs(quarter - round(quarter)) < 1e-4:
            snap = period[int(round(quarter)) % 2] * size
        done = set()
        for f0 in range(self.nf):
            if f0 in done:
                continue
            region = self.flood(f0, lambda p, q: float(self.n[p] @ self.n[q]) > cossmooth, done)
            # flat patches inside the region
            patch, patches, seen = {}, [], set()
            for f in sorted(region, key=lambda i: -self.area[i]):
                if f in seen:
                    continue
                n0 = self.n[f]
                got = self.flood(f, lambda p, q: float(n0 @ self.n[q]) > cosflat, seen)
                for g in got:
                    patch[g] = len(patches)
                patches.append(got)
            total = float(self.area[region].sum())
            chart = {}                                      # face -> number of its chart
            kinds = []                                      # 'FLAT' or ('BELT', seam)
            if len(patches) > 2:
                for _a, comp, axis, slope in self.belts(region, patch):
                    if any(f in chart for f in comp) or not self.unroll_belt(comp, axis, slope):
                        continue
                    kinds.append(('BELT', self.seam(comp)))
                    for f in comp:
                        chart[f] = len(kinds) - 1
            for fs in patches:
                area = float(self.area[fs].sum())
                if len(patches) > 1 and area < 0.06 * total or any(f in chart for f in fs):
                    continue
                fr = _frame(_unit((self.n[fs] * self.area[fs][:, None]).sum(0)))
                for f in fs:
                    self.project(f, fr)
                    chart[f] = len(kinds)
                if spun:
                    li = np.concatenate([np.arange(self.off[f], self.off[f + 1]) for f in fs])
                    lo, hi = self.uv[li].min(0), self.uv[li].max(0)
                    self.uv[li] -= (lo + hi) / 2
                kinds.append(('FLAT', None))
            rest = [f for f in region if f not in chart]
            if rest and float(self.area[rest].sum()) > 0.5 * total:
                self.box(rest)
            elif rest:
                left = set(rest)
                heap = [(0.0, f, g, lf) for f in chart for g, lf in self.adj[f] if g in left]
                heapq.heapify(heap)
                while heap:
                    d, p, f, lp = heapq.heappop(heap)
                    if f not in left:
                        continue
                    if not self.hinge(p, f, lp):
                        continue
                    left.discard(f)
                    chart[f] = chart[p]
                    for g, lf in self.adj[f]:
                        if g in left:
                            heapq.heappush(heap, (d + 1.0, f, g, lf))
                if left:
                    self.box(left)
            for k, (what, seam) in enumerate(kinds):
                if what != 'BELT' or (seam is None and not spun):
                    continue
                li = np.concatenate([np.arange(self.off[f], self.off[f + 1]) for f in region if chart.get(f) == k])
                if spun:
                    # circles around the axis: only the height counts, kept away from zero
                    self.uv[li, 1] += self.uv[li, 0].max() - self.uv[li, 0].min() - self.uv[li, 1].min()
                    self.uv[li, 0] *= 1e-3
                elif snap > 0 and seam[0] > 1.5 * snap:
                    around, at = seam
                    self.uv[li, 0] = (self.uv[li, 0] - at) * round(around / snap) * snap / around


def write_uvs(me, faces, scale, size, kind, rotation=0.0):
    """Lay the faces out in the grip's own UV map. The part's other maps, and which one is active, stay as they are."""
    lay = me.uv_layers.get(UV)
    if lay is None:
        act = me.uv_layers.active.name if me.uv_layers.active else None
        ren = next((u.name for u in me.uv_layers if u.active_render), None)
        lay = me.uv_layers.new(name=UV, do_init=False)
        if lay is None:
            return False
        if act:
            me.uv_layers.active = me.uv_layers[act]
        if ren:
            me.uv_layers[ren].active_render = True
        lay = me.uv_layers[UV]
    r = _Unroll(me, faces, scale)
    if r.nf > MAX_UNROLL:
        r.box(range(r.nf))
    else:
        r.run(size, PATTERNS[kind].period, rotation, kind == 'SPUN')
    buf = np.empty(len(me.loops) * 2, np.float32)
    lay.data.foreach_get("uv", buf)
    buf = buf.reshape(-1, 2)
    buf[r.loops] = r.uv
    lay.data.foreach_set("uv", buf.ravel())
    return True


# ------------------------------------------------------------------------------------------------ operator
class MODPRO_OT_surface_grip(bpy.types.Operator):
    """Knurling, weaves, metal finishes or panel lines as a material on the selected faces: relief with no geometry"""
    bl_idname = "modpro.surface_grip"
    bl_label = "Surface Grip"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Pattern", items=KINDS, default='KNURL')
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                        description="Size of one repeat of the pattern (0: from the size of the part)")
    depth: FloatProperty(name="Depth", default=0.5, min=0.0, max=2.0, subtype='FACTOR',
                         description="Height of the relief. It follows Size")
    rough: FloatProperty(name="Roughness", default=0.2, min=0.0, max=1.0, subtype='FACTOR',
                         description="How much the pattern changes the material's roughness")
    rotation: FloatProperty(name="Rotation", default=0.0, min=-2 * math.pi, max=2 * math.pi, subtype='ANGLE',
                            description="Turn the pattern on the surface")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and o.data.library is None and \
            o.mode in {'OBJECT', 'EDIT'}

    def execute(self, context):
        o = context.active_object
        me = o.data
        edit = o.mode == 'EDIT'
        if edit:
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            faces = [p.index for p in me.polygons if p.select] if edit else list(range(len(me.polygons)))
            if not faces:
                self.report({'WARNING'}, "Select the faces that get the grip" if edit else "This part has no faces")
                return {'CANCELLED'}
            scale = o.matrix_world.to_scale()
            dims = [(max(c[i] for c in o.bound_box) - min(c[i] for c in o.bound_box)) * abs(scale[i]) for i in range(3)]
            size = self.size or max(max(dims), 1e-4) / 80 * PATTERNS[self.kind].auto
            if not write_uvs(me, faces, scale, size, self.kind, self.rotation):
                self.report({'WARNING'}, "This part has no room for another UV map (8 is Blender's limit)")
                return {'CANCELLED'}
            self._assign(o, me, faces, size)
            me.update()
        finally:
            if edit:
                bpy.ops.object.mode_set(mode='EDIT')
        self.report({'INFO'}, f"{PATTERNS[self.kind].label} is on: see it in Material Preview or Rendered")
        return {'FINISHED'}

    def _assign(self, o, me, faces, size):
        """One grip material per material found on the faces; a slot that only held the old grip is used again."""
        idx = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", idx)
        ns = len(me.materials)
        idx = np.where(idx < ns, idx, max(ns - 1, 0)).astype(np.int32)
        chosen = np.zeros(len(idx), bool)
        chosen[faces] = True
        if not ns and not chosen.all():
            me.materials.append(None)                       # the other faces keep having no material
        groups = {}
        for s in sorted({int(i) for i in idx[chosen]}):
            mat = o.material_slots[s].material if s < ns else None
            key = (mat.get("mako_grip_source") or "" if is_grip(mat) else mat.name) if mat is not None else ""
            groups.setdefault(key, []).append((s, mat))
        new_idx = idx.copy()
        for slots in groups.values():
            src = next((m for _s, m in slots if m is not None and not is_grip(m)), None) or slots[0][1]
            mat = make_material(self.kind, size, self.depth, self.rough, src, self.rotation)
            free = next((s for s, m in slots if is_grip(m) and not (idx[~chosen] == s).any()), None)
            if free is None:
                me.materials.append(mat)
                free = len(me.materials) - 1
                if o.material_slots[free].material is not mat:
                    o.material_slots[free].material = mat
            else:
                o.material_slots[free].material = mat
            for s, m in slots:
                new_idx[chosen & (idx == s)] = free
            for m in {m for _s, m in slots if is_grip(m)}:
                if m.users == 0:
                    bpy.data.materials.remove(m)
        me.polygons.foreach_set("material_index", new_idx)


def register():
    bpy.utils.register_class(MODPRO_OT_surface_grip)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_surface_grip)
