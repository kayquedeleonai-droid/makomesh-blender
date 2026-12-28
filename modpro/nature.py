# Mako Mesh — Nature: scatter rocks, grass or your own parts, and grow hair / fur
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Nature: scatter rocks, grass (with wind) or your own parts on a surface, and grow hair / fur.

Everything is a live Geometry Nodes modifier on the surface: change density, size, spacing, slope, seed... and
it updates. Values are in meters (real scale). Rocks and grass tufts are generated meshes kept in a hidden
library collection; hair is real curves that render as hair."""

import random
from math import cos, pi, radians, sin

import bmesh
import bpy
from bpy.props import EnumProperty, StringProperty
from mathutils import Vector, noise

SCATTER_GROUP = "Mako Scatter"
FUR_GROUP = "Mako Fur"
FUR_KEY = "modpro_fur_of"
LIB = "Mako Nature Library"


# ---------------------------------------------------------------------------
# node helpers
# ---------------------------------------------------------------------------

def S(sockets, name, index=0):
    """Socket by identifier first (stable across Blender versions: 'Fac' stays the identifier after a rename),
    then the enabled socket by name (the n-th with that name)."""
    found = [s for s in sockets if s.name == name and getattr(s, "enabled", True)]
    if index == 0:
        ids = [s for s in sockets if s.identifier == name]
        en = [s for s in ids if getattr(s, "enabled", True)]
        if en:
            return en[0]                 # an enabled socket with that identifier
        if found:
            return found[0]              # (a hidden per-type socket can carry the identifier: Random Value 4.x)
        if ids:
            return ids[0]
    if not found:
        found = [s for s in sockets if s.name == name]
    return found[index] if len(found) > index else None


def enabled_sockets(sockets):
    """Visible sockets only, in order. Up to Blender 5.1 an INT Compare node still has the hidden float A/B at
    index 0/1 (a link there is silently ignored); use this instead of inputs[0] / inputs[1]."""
    return [s for s in sockets if getattr(s, "enabled", True)]


def needs_blender(major, minor=0):
    """'' when this Blender is at least major.minor, else the message for a greyed-out tool."""
    if bpy.app.version >= (major, minor, 0):
        return ""
    return f"Needs Blender {major}.{minor} or newer"


def _new_group(name, inputs):
    g = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    for sname, stype, default, lo, hi, desc in inputs:
        sock = g.interface.new_socket(sname, in_out='INPUT', socket_type=stype)
        if default is not None:
            sock.default_value = default
        if lo is not None and hasattr(sock, "min_value"):
            sock.min_value = lo
        if hi is not None and hasattr(sock, "max_value"):
            sock.max_value = hi
        if desc:
            sock.description = desc
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    return g


def set_subtypes(g, names, subtype):
    """Give the named group inputs a subtype (DISTANCE, ANGLE ...). Blender 4.4 replaces an interface socket when
    its subtype changes, so iterating items_tree while setting it crashes there: look each one up afresh."""
    for nm in [it.name for it in g.interface.items_tree if getattr(it, "name", "") in names]:
        it = next((x for x in g.interface.items_tree if getattr(x, "name", "") == nm and hasattr(x, "subtype")), None)
        if it is not None:
            it.subtype = subtype


def _math(g, op, a=None, b=None, links=None):
    n = g.nodes.new('ShaderNodeMath')
    n.operation = op
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            g.links.new(v, n.inputs[i])
    return n.outputs[0]


def _vmath(g, op, a=None, b=None):
    n = g.nodes.new('ShaderNodeVectorMath')
    n.operation = op
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (tuple, list, Vector)):
            n.inputs[i].default_value = v
        else:
            g.links.new(v, n.inputs[i])
    return n


def _random(g, kind, lo, hi, seed, offset):
    n = g.nodes.new('FunctionNodeRandomValue')
    n.data_type = kind
    for name, v in (("Min", lo), ("Max", hi)):
        sk = S(n.inputs, name)
        if isinstance(v, (int, float)):
            sk.default_value = v
        else:
            g.links.new(v, sk)
    sd = S(n.inputs, "Seed")
    g.links.new(_math(g, 'ADD', seed, offset), sd)
    return S(n.outputs, "Value")


def scatter_group():
    g = bpy.data.node_groups.get(SCATTER_GROUP)
    if g is not None and not any(getattr(it, "name", "") == "Max Height" for it in g.interface.items_tree):
        g.name = SCATTER_GROUP + " v1"          # an older file: keep it for its scatters, build the new one
        g = None
    if g is not None:
        return g
    g = _new_group(SCATTER_GROUP, [
        ("Collection", 'NodeSocketCollection', None, None, None, "What to scatter"),
        ("Density", 'NodeSocketFloat', 5.0, 0.0, 100000.0, "Copies per square meter"),
        ("Spacing", 'NodeSocketFloat', 0.1, 0.0, 100.0, "Minimum distance between copies (no overlaps)"),
        ("Size Min", 'NodeSocketFloat', 0.8, 0.0, 1000.0, None),
        ("Size Max", 'NodeSocketFloat', 1.2, 0.0, 1000.0, None),
        ("Follow Surface", 'NodeSocketFloat', 0.7, 0.0, 1.0, "0 = stand straight up, 1 = follow the surface"),
        ("Random Turn", 'NodeSocketFloat', 1.0, 0.0, 1.0, "Random turn around the up axis"),
        ("Random Tilt", 'NodeSocketFloat', 0.15, 0.0, 1.5, "Random lean (radians)"),
        ("Max Slope", 'NodeSocketFloat', radians(50), 0.0, pi, "Only where the ground is flatter than this"),
        ("Wind", 'NodeSocketFloat', 0.0, 0.0, 2.0, "Sway animated over time (grass)"),
        ("Viewport %", 'NodeSocketFloat', 1.0, 0.01, 1.0, "Show fewer in the viewport (render shows all)"),
        ("Seed", 'NodeSocketInt', 0, 0, 100000, None),
        ("Min Height", 'NodeSocketFloat', -1e6, None, None, "Nothing below this height (world, meters)"),
        ("Max Height", 'NodeSocketFloat', 1e6, None, None, "Nothing above this height (world, meters)"),
        ("Realize", 'NodeSocketBool', False, None, None, "Turn the copies into real mesh (used when applying)"),
    ])
    for it in list(g.interface.items_tree):   # snapshot: changing items while iterating crashes 4.4
        if getattr(it, "name", "") == "Max Slope":
            it.subtype = 'ANGLE'
    N, L = g.nodes, g.links
    gi = N.new('NodeGroupInput')
    go = N.new('NodeGroupOutput')
    I = lambda name: gi.outputs[name]
    # world rotation of the surface object, so slope and "up" are real-world even on rotated parts
    selfo = N.new('GeometryNodeSelfObject')
    oinf = N.new('GeometryNodeObjectInfo')
    oinf.transform_space = 'ORIGINAL'
    L.new(selfo.outputs[0], S(oinf.inputs, "Object"))
    obj_rot = S(oinf.outputs, "Rotation")
    inv = N.new('FunctionNodeInvertRotation')
    L.new(obj_rot, inv.inputs[0])
    local_up = N.new('FunctionNodeRotateVector')
    S(local_up.inputs, "Vector").default_value = (0, 0, 1)
    L.new(inv.outputs[0], S(local_up.inputs, "Rotation"))
    # slope mask: world normal.z >= cos(max slope)
    nrm = N.new('GeometryNodeInputNormal')
    wn = N.new('FunctionNodeRotateVector')
    L.new(S(nrm.outputs, "Normal"), S(wn.inputs, "Vector"))
    L.new(obj_rot, S(wn.inputs, "Rotation"))
    sep = N.new('ShaderNodeSeparateXYZ')
    L.new(wn.outputs[0], sep.inputs[0])
    cmp = N.new('FunctionNodeCompare')
    cmp.data_type = 'FLOAT'
    cmp.operation = 'GREATER_EQUAL'
    L.new(sep.outputs["Z"], S(cmp.inputs, "A"))
    L.new(_math(g, 'COSINE', I("Max Slope")), S(cmp.inputs, "B"))
    # density: fewer in the viewport
    isv = N.new('GeometryNodeIsViewport')
    sw = N.new('GeometryNodeSwitch')
    sw.input_type = 'FLOAT'
    L.new(isv.outputs[0], S(sw.inputs, "Switch"))
    L.new(I("Density"), S(sw.inputs, "False"))
    L.new(_math(g, 'MULTIPLY', I("Density"), I("Viewport %")), S(sw.inputs, "True"))
    dist = N.new('GeometryNodeDistributePointsOnFaces')
    dist.distribute_method = 'POISSON'
    L.new(I("Geometry"), S(dist.inputs, "Mesh"))
    # height band (world Z)
    wpos = N.new('FunctionNodeTransformPoint')
    L.new(N.new('GeometryNodeInputPosition').outputs[0], S(wpos.inputs, "Vector"))
    L.new(S(oinf.outputs, "Transform"), S(wpos.inputs, "Transform"))
    wz = N.new('ShaderNodeSeparateXYZ')
    L.new(wpos.outputs[0], wz.inputs[0])
    above = N.new('FunctionNodeCompare')
    above.data_type = 'FLOAT'
    above.operation = 'GREATER_EQUAL'
    L.new(wz.outputs["Z"], S(above.inputs, "A"))
    L.new(I("Min Height"), S(above.inputs, "B"))
    below = N.new('FunctionNodeCompare')
    below.data_type = 'FLOAT'
    below.operation = 'LESS_EQUAL'
    L.new(wz.outputs["Z"], S(below.inputs, "A"))
    L.new(I("Max Height"), S(below.inputs, "B"))
    band = N.new('FunctionNodeBooleanMath')
    band.operation = 'AND'
    L.new(S(above.outputs, "Result"), band.inputs[0])
    L.new(S(below.outputs, "Result"), band.inputs[1])
    on_face = N.new('GeometryNodeFieldOnDomain')                    # slope judged per face, not blurred per vertex
    on_face.domain = 'FACE'
    on_face.data_type = 'BOOLEAN'
    L.new(S(cmp.outputs, "Result"), on_face.inputs[0])
    L.new(on_face.outputs[0], S(dist.inputs, "Selection"))
    # height: per point (a face-centre test would let points through high on big sloping faces)
    outside = N.new('FunctionNodeBooleanMath')
    outside.operation = 'NOT'
    L.new(band.outputs[0], outside.inputs[0])
    cull = N.new('GeometryNodeDeleteGeometry')
    cull.domain = 'POINT'
    L.new(S(dist.outputs, "Points"), S(cull.inputs, "Geometry"))
    L.new(outside.outputs[0], S(cull.inputs, "Selection"))
    _culled = S(cull.outputs, "Geometry")
    L.new(I("Spacing"), S(dist.inputs, "Distance Min"))
    L.new(S(sw.outputs, "Output"), S(dist.inputs, "Density Max"))
    L.new(I("Seed"), S(dist.inputs, "Seed"))
    # rotation: up blended with the surface normal, random turn, tilt, wind
    mix = N.new('ShaderNodeMix')
    mix.data_type = 'VECTOR'
    L.new(I("Follow Surface"), S(mix.inputs, "Factor"))
    L.new(local_up.outputs[0], S(mix.inputs, "A"))
    L.new(S(dist.outputs, "Normal"), S(mix.inputs, "B"))
    align = N.new('FunctionNodeAlignRotationToVector')
    align.axis = 'Z'
    L.new(S(mix.outputs, "Result"), S(align.inputs, "Vector"))
    turn = N.new('FunctionNodeAxisAngleToRotation')
    S(turn.inputs, "Axis").default_value = (0, 0, 1)
    L.new(_math(g, 'MULTIPLY', _random(g, 'FLOAT', 0.0, 2 * pi, I("Seed"), 11), I("Random Turn")), S(turn.inputs, "Angle"))
    r1 = N.new('FunctionNodeRotateRotation')
    r1.rotation_space = 'LOCAL'
    L.new(S(align.outputs, "Rotation"), S(r1.inputs, "Rotation"))
    L.new(S(turn.outputs, "Rotation"), S(r1.inputs, "Rotate By"))
    # tilt + wind sway around local X
    tilt_amt = _random(g, 'FLOAT', -1.0, 1.0, I("Seed"), 23)
    tilt = _math(g, 'MULTIPLY', tilt_amt, I("Random Tilt"))
    t = N.new('GeometryNodeInputSceneTime')
    pos = N.new('GeometryNodeInputPosition')
    wind_in = _vmath(g, 'ADD', pos.outputs[0])
    comb = N.new('ShaderNodeCombineXYZ')
    L.new(_math(g, 'MULTIPLY', S(t.outputs, "Seconds"), 0.8), comb.inputs["X"])
    L.new(comb.outputs[0], wind_in.inputs[1])
    nz = N.new('ShaderNodeTexNoise')
    S(nz.inputs, "Scale").default_value = 0.6
    L.new(wind_in.outputs[0], S(nz.inputs, "Vector"))
    sway = _math(g, 'MULTIPLY', _math(g, 'SUBTRACT', S(nz.outputs, "Fac") or S(nz.outputs, "Factor"), 0.5), I("Wind"))
    tilt_total = _math(g, 'ADD', tilt, sway)
    tx = N.new('FunctionNodeAxisAngleToRotation')
    S(tx.inputs, "Axis").default_value = (1, 0, 0)
    L.new(tilt_total, S(tx.inputs, "Angle"))
    r2 = N.new('FunctionNodeRotateRotation')
    r2.rotation_space = 'LOCAL'
    L.new(S(r1.outputs, "Rotation"), S(r2.inputs, "Rotation"))
    L.new(S(tx.outputs, "Rotation"), S(r2.inputs, "Rotate By"))
    # instances
    ci = N.new('GeometryNodeCollectionInfo')
    ci.transform_space = 'ORIGINAL'
    L.new(I("Collection"), S(ci.inputs, "Collection"))
    S(ci.inputs, "Separate Children").default_value = True
    S(ci.inputs, "Reset Children").default_value = True
    iop = N.new('GeometryNodeInstanceOnPoints')
    L.new(_culled, S(iop.inputs, "Points"))
    L.new(S(ci.outputs, "Instances"), S(iop.inputs, "Instance"))
    S(iop.inputs, "Pick Instance").default_value = True
    L.new(_random(g, 'INT', 0, 10000, I("Seed"), 37), S(iop.inputs, "Instance Index"))
    L.new(S(r2.outputs, "Rotation"), S(iop.inputs, "Rotation"))
    L.new(_random(g, 'FLOAT', I("Size Min"), I("Size Max"), I("Seed"), 53), S(iop.inputs, "Scale"))
    real = N.new('GeometryNodeRealizeInstances')
    L.new(S(iop.outputs, "Instances"), S(real.inputs, "Geometry"))
    L.new(I("Realize"), S(real.inputs, "Selection"))
    join = N.new('GeometryNodeJoinGeometry')
    L.new(S(real.outputs, "Geometry"), join.inputs[0])
    L.new(I("Geometry"), join.inputs[0])
    L.new(join.outputs[0], go.inputs[0])
    return g


def fur_group():
    g = bpy.data.node_groups.get(FUR_GROUP)
    if g is not None:
        return g
    g = _new_group(FUR_GROUP, [
        ("Surface", 'NodeSocketObject', None, None, None, "The body the hair grows from"),
        ("Density", 'NodeSocketFloat', 3000.0, 0.0, 1e7, "Hairs per square meter"),
        ("Length", 'NodeSocketFloat', 0.03, 0.0, 100.0, None),
        ("Length Random", 'NodeSocketFloat', 0.3, 0.0, 1.0, None),
        ("Thickness", 'NodeSocketFloat', 0.0004, 0.0, 1.0, "Hair radius at the root"),
        ("Gravity", 'NodeSocketFloat', 0.3, 0.0, 3.0, "How much the hair droops"),
        ("Frizz", 'NodeSocketFloat', 0.15, 0.0, 3.0, "Random waviness"),
        ("Steps", 'NodeSocketInt', 6, 2, 64, "Points per hair"),
        ("Viewport %", 'NodeSocketFloat', 0.2, 0.01, 1.0, "Show fewer hairs in the viewport"),
        ("Seed", 'NodeSocketInt', 0, 0, 100000, None),
        ("Material", 'NodeSocketMaterial', None, None, None, None),
    ])
    N, L = g.nodes, g.links
    gi = N.new('NodeGroupInput')
    go = N.new('NodeGroupOutput')
    I = lambda name: gi.outputs[name]
    isv = N.new('GeometryNodeIsViewport')
    sw = N.new('GeometryNodeSwitch')
    sw.input_type = 'FLOAT'
    L.new(isv.outputs[0], S(sw.inputs, "Switch"))
    L.new(I("Density"), S(sw.inputs, "False"))
    L.new(_math(g, 'MULTIPLY', I("Density"), I("Viewport %")), S(sw.inputs, "True"))
    surf = N.new('GeometryNodeObjectInfo')
    surf.transform_space = 'ORIGINAL'          # hair object sits on the surface with the same transform
    L.new(I("Surface"), S(surf.inputs, "Object"))
    dist = N.new('GeometryNodeDistributePointsOnFaces')
    dist.distribute_method = 'RANDOM'
    L.new(S(surf.outputs, "Geometry"), S(dist.inputs, "Mesh"))
    L.new(S(sw.outputs, "Output"), S(dist.inputs, "Density"))
    L.new(I("Seed"), S(dist.inputs, "Seed"))
    line = N.new('GeometryNodeCurvePrimitiveLine')
    S(line.inputs, "End").default_value = (0, 0, 1)
    res = N.new('GeometryNodeResampleCurve')
    L.new(S(line.outputs, "Curve"), S(res.inputs, "Curve"))
    L.new(I("Steps"), S(res.inputs, "Count"))
    align = N.new('FunctionNodeAlignRotationToVector')
    align.axis = 'Z'
    L.new(S(dist.outputs, "Normal"), S(align.inputs, "Vector"))
    iop = N.new('GeometryNodeInstanceOnPoints')
    L.new(S(dist.outputs, "Points"), S(iop.inputs, "Points"))
    L.new(S(res.outputs, "Curve"), S(iop.inputs, "Instance"))
    L.new(S(align.outputs, "Rotation"), S(iop.inputs, "Rotation"))
    rnd = _random(g, 'FLOAT', 0.0, 1.0, I("Seed"), 7)
    length = _math(g, 'MULTIPLY', I("Length"), _math(g, 'SUBTRACT', 1.0, _math(g, 'MULTIPLY', rnd, I("Length Random"))))
    L.new(length, S(iop.inputs, "Scale"))
    real = N.new('GeometryNodeRealizeInstances')
    L.new(S(iop.outputs, "Instances"), S(real.inputs, "Geometry"))
    # droop (gravity) and frizz grow towards the tip
    sp = N.new('GeometryNodeSplineParameter')
    tt = _math(g, 'MULTIPLY', S(sp.outputs, "Factor"), S(sp.outputs, "Factor"))
    droop = N.new('ShaderNodeCombineXYZ')
    L.new(_math(g, 'MULTIPLY', _math(g, 'MULTIPLY', tt, I("Gravity")), _math(g, 'MULTIPLY', I("Length"), -1.0)),
          droop.inputs["Z"])
    pos = N.new('GeometryNodeInputPosition')
    nz = N.new('ShaderNodeTexNoise')
    S(nz.inputs, "Scale").default_value = 40.0
    L.new(pos.outputs[0], S(nz.inputs, "Vector"))
    centred = _vmath(g, 'SUBTRACT', S(nz.outputs, "Color"), (0.5, 0.5, 0.5))
    fr = _vmath(g, 'SCALE', centred.outputs[0])
    L.new(_math(g, 'MULTIPLY', _math(g, 'MULTIPLY', S(sp.outputs, "Factor"), I("Frizz")), I("Length")), S(fr.inputs, "Scale"))
    off = _vmath(g, 'ADD', droop.outputs[0], fr.outputs[0])
    setp = N.new('GeometryNodeSetPosition')
    L.new(S(real.outputs, "Geometry"), S(setp.inputs, "Geometry"))
    L.new(off.outputs[0], S(setp.inputs, "Offset"))
    rad = N.new('GeometryNodeSetCurveRadius')
    L.new(S(setp.outputs, "Geometry"), S(rad.inputs, "Curve"))
    L.new(_math(g, 'MULTIPLY', I("Thickness"), _math(g, 'SUBTRACT', 1.0, _math(g, 'MULTIPLY', S(sp.outputs, "Factor"), 0.85))),
          S(rad.inputs, "Radius"))
    mat = N.new('GeometryNodeSetMaterial')
    L.new(S(rad.outputs, "Curve"), S(mat.inputs, "Geometry"))
    L.new(I("Material"), S(mat.inputs, "Material"))
    L.new(S(mat.outputs, "Geometry"), go.inputs[0])
    return g


# ---------------------------------------------------------------------------
# modifier inputs (Blender 5 API with a Blender 4 fallback)
# ---------------------------------------------------------------------------

def _ident(mod, name):
    for it in mod.node_group.interface.items_tree:
        if getattr(it, "in_out", None) == 'INPUT' and it.name == name:
            return it.identifier
    return None


def input_ref(mod, name):
    """(data, property) to draw/set a modifier input."""
    ident = _ident(mod, name)
    if ident is None:
        return None, None
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):
        return getattr(props.inputs, ident), "value"
    return mod, f'["{ident}"]'


def set_input(mod, name, value):
    data, prop = input_ref(mod, name)
    if data is None:
        return
    if prop == "value":
        data.value = value
        if bpy.app.version < (5, 3, 0):     # 5.2 has this API but doesn't re-evaluate on its own
            try:
                mod.id_data.update_tag()
            except (AttributeError, TypeError, ReferenceError):
                pass
    else:
        mod[prop[2:-2]] = value
        try:                    # Blender 4.x: an ID property change alone doesn't re-evaluate the modifier
            mod.id_data.update_tag()
        except (AttributeError, TypeError, ReferenceError):
            pass


def get_input(mod, name):
    data, prop = input_ref(mod, name)
    if data is None:
        return None
    return data.value if prop == "value" else mod[prop[2:-2]]


# ---------------------------------------------------------------------------
# library: rocks and grass
# ---------------------------------------------------------------------------

def _lib(name):
    """A collection kept out of the scene: its objects are only seen as scattered copies."""
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
    return c


def _mat(name, color, rough=0.6, extra=None):
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.diffuse_color = (*color, 1)
        m.use_nodes = True
        b = m.node_tree.nodes.get("Principled BSDF")
        if b:
            b.inputs["Base Color"].default_value = (*color, 1)
            b.inputs["Roughness"].default_value = rough
            if extra:
                extra(m, b)
    return m


def make_rock(name, seed, size=1.0, detail=3):
    rnd = random.Random(seed)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=detail, radius=0.5)
    sx, sy, sz = 1.0, rnd.uniform(0.6, 1.0), rnd.uniform(0.35, 0.75)
    off = Vector((rnd.uniform(-100, 100), rnd.uniform(-100, 100), rnd.uniform(-100, 100)))
    for v in bm.verts:
        p = v.co.copy()
        n = noise.fractal(p * 2.2 + off, 0.9, 2.0, 4)
        chip = noise.cell(p * 3.0 + off) * 0.25
        k = 1.0 + 0.32 * n - chip
        v.co = Vector((p.x * sx, p.y * sy, p.z * sz)) * k * size
    zmin = min(v.co.z for v in bm.verts)
    cut = zmin + (0.18 * size)
    for v in bm.verts:                      # flat-ish bottom so it sits on the ground
        if v.co.z < cut:
            v.co.z = cut + (v.co.z - cut) * 0.15
    zmin = min(v.co.z for v in bm.verts)
    for v in bm.verts:
        v.co.z -= zmin
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(_mat("Mako Rock", (0.16, 0.15, 0.14), 0.85))
    return ob


def make_tuft(name, seed, height=0.18, blades=9):
    rnd = random.Random(seed)
    bm = bmesh.new()
    for _b in range(blades):
        h = height * rnd.uniform(0.6, 1.15)
        w = h * rnd.uniform(0.035, 0.06)
        a = rnd.uniform(0, 2 * pi)
        lean = rnd.uniform(0.15, 0.6)
        r0 = rnd.uniform(0, height * 0.12)
        base = Vector((cos(a) * r0, sin(a) * r0, 0))
        d = Vector((cos(a), sin(a), 0))
        side = Vector((-sin(a), cos(a), 0))
        rows = []
        segs = 4
        for k in range(segs + 1):
            t = k / segs
            c = base + d * (lean * h * t * t) + Vector((0, 0, h * t))
            ww = w * (1.0 - t) ** 0.8 + 1e-4
            rows.append((bm.verts.new(c - side * ww), bm.verts.new(c + side * ww)))
        for (a0, a1), (b0, b1) in zip(rows, rows[1:]):
            f = bm.faces.new((a0, a1, b1, b0))
            f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)

    def grass(m, b):
        nt = m.node_tree
        info = nt.nodes.new('ShaderNodeObjectInfo')
        ramp = nt.nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].color = (0.08, 0.22, 0.03, 1)
        ramp.color_ramp.elements[1].color = (0.35, 0.5, 0.12, 1)
        nt.links.new(info.outputs["Random"], ramp.inputs[0])
        nt.links.new(ramp.outputs[0], b.inputs["Base Color"])
        if "Transmission Weight" in b.inputs:
            b.inputs["Transmission Weight"].default_value = 0.1
    ob.data.materials.append(_mat("Mako Grass", (0.18, 0.35, 0.07), 0.5, grass))
    return ob


def rock_library(count=6, size=1.0):
    c = _lib("Mako Rocks")
    if len(c.objects) < count:
        for i in range(len(c.objects), count):
            c.objects.link(make_rock(f"Rock {i + 1}", 1000 + i * 17, size))
    return c


def grass_library(count=5, height=0.18):
    c = _lib("Mako Grass")
    if len(c.objects) < count:
        for i in range(len(c.objects), count):
            c.objects.link(make_tuft(f"Grass Tuft {i + 1}", 2000 + i * 31, height))
    return c


def hair_material(color=(0.25, 0.15, 0.08)):
    m = bpy.data.materials.get("Mako Hair")
    if m is None:
        m = bpy.data.materials.new("Mako Hair")
        m.use_nodes = True
        nt = m.node_tree
        out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
        try:
            hb = nt.nodes.new('ShaderNodeBsdfHairPrincipled')
            hb.parametrization = 'COLOR'
            hb.inputs["Color"].default_value = (*color, 1)
            nt.links.new(hb.outputs[0], out.inputs["Surface"])
        except (RuntimeError, KeyError, AttributeError):
            pass
        m.diffuse_color = (*color, 1)
    return m


PRESETS = {
    'ROCKS': dict(Density=1.5, Spacing=0.45, **{"Size Min": 0.2, "Size Max": 0.7, "Follow Surface": 0.6,
                  "Random Turn": 1.0, "Random Tilt": 0.35, "Max Slope": radians(55), "Wind": 0.0,
                  "Viewport %": 1.0}),
    'PEBBLES': dict(Density=40.0, Spacing=0.05, **{"Size Min": 0.03, "Size Max": 0.09, "Follow Surface": 0.9,
                    "Random Turn": 1.0, "Random Tilt": 0.5, "Max Slope": radians(40), "Wind": 0.0,
                    "Viewport %": 1.0}),
    'GRASS': dict(Density=350.0, Spacing=0.03, **{"Size Min": 0.7, "Size Max": 1.3, "Follow Surface": 0.85,
                  "Random Turn": 1.0, "Random Tilt": 0.2, "Max Slope": radians(45), "Wind": 0.25,
                  "Viewport %": 0.3}),
    'CUSTOM': dict(Density=3.0, Spacing=0.3, **{"Size Min": 0.8, "Size Max": 1.2, "Follow Surface": 0.5,
                   "Random Turn": 1.0, "Random Tilt": 0.1, "Max Slope": radians(60), "Wind": 0.0,
                   "Viewport %": 1.0}),
}
FUR_PRESETS = {
    'FUR': dict(Density=40000.0, Length=0.025, **{"Length Random": 0.35, "Thickness": 0.00025, "Gravity": 0.25,
                "Frizz": 0.25, "Steps": 5, "Viewport %": 0.1}),
    'HAIR': dict(Density=8000.0, Length=0.25, **{"Length Random": 0.25, "Thickness": 0.0003, "Gravity": 1.2,
                 "Frizz": 0.08, "Steps": 16, "Viewport %": 0.15}),
    'GRASS_HAIR': dict(Density=6000.0, Length=0.12, **{"Length Random": 0.5, "Thickness": 0.0012, "Gravity": 0.2,
                       "Frizz": 0.05, "Steps": 5, "Viewport %": 0.2}),
}


def prepare_apply(mod):
    """Before a scatter / hair is applied: full render density, copies made real (or they would be lost)."""
    g = mod.node_group
    if g is None or not (g.name.startswith(SCATTER_GROUP) or g.name.split(".")[0] == FUR_GROUP):
        return
    set_input(mod, "Viewport %", 1.0)
    if _ident(mod, "Realize"):
        set_input(mod, "Realize", True)


def _ours(m):
    return m.type == 'NODES' and m.node_group is not None and (m.node_group.name.startswith(SCATTER_GROUP)
                                                              or m.node_group.name.split(".")[0] == FUR_GROUP)


def is_fur(m):
    return m.node_group is not None and m.node_group.name.split(".")[0] == FUR_GROUP


def nature_mods(obj):
    """[(owner object, modifier)]: scatters on the surface and the hair grown on it."""
    if obj is None:
        return []
    if obj.type == 'CURVES' and obj.get(FUR_KEY):
        return [(obj, m) for m in obj.modifiers if _ours(m)]
    out = [(obj, m) for m in getattr(obj, "modifiers", []) if _ours(m)]
    if obj.type == 'MESH':
        for h in fur_objects(obj):
            out += [(h, m) for m in h.modifiers if _ours(m)]
    return out


def find(context, owner_name, mod_name):
    o = bpy.data.objects.get(owner_name)
    return (o, o.modifiers.get(mod_name)) if o is not None else (None, None)


def add_scatter(context, surface, kind, collection=None, name=None):
    if kind == 'ROCKS' or kind == 'PEBBLES':
        collection = rock_library()
    elif kind == 'GRASS':
        collection = grass_library()
    m = surface.modifiers.new(name or {"ROCKS": "Rocks", "PEBBLES": "Pebbles", "GRASS": "Grass"}.get(kind, "Scatter"),
                              'NODES')
    m.node_group = scatter_group()
    set_input(m, "Collection", collection)
    for k, v in PRESETS[kind].items():
        set_input(m, k, v)
    set_input(m, "Seed", random.randint(0, 9999))
    return m


def fur_objects(surface):
    return [o for o in bpy.data.objects if o.get(FUR_KEY) == surface.name and o.type == 'CURVES'
            and o.parent == surface]


def add_fur(context, surface, preset='FUR'):
    """A Hair Curves object glued to the surface (renders as real hair in Cycles and EEVEE)."""
    label = {"FUR": "Fur", "HAIR": "Hair", "GRASS_HAIR": "Grass Strands"}[preset]
    data = bpy.data.hair_curves.new(f"{label} · {surface.name}")
    hair = bpy.data.objects.new(f"{label} · {surface.name}", data)
    for c in surface.users_collection:
        c.objects.link(hair)
    hair.parent = surface
    hair.matrix_parent_inverse.identity()
    hair[FUR_KEY] = surface.name
    hair.hide_select = False
    m = hair.modifiers.new(label, 'NODES')
    m.node_group = fur_group()
    set_input(m, "Surface", surface)
    mat = hair_material((0.25, 0.15, 0.08) if preset != 'GRASS_HAIR' else (0.15, 0.35, 0.06))
    data.materials.append(mat)
    for k, v in FUR_PRESETS[preset].items():
        set_input(m, k, v)
    set_input(m, "Material", mat)
    set_input(m, "Seed", random.randint(0, 9999))
    return m


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _surface(context):
    o = context.active_object
    return o if o is not None and o.type == 'MESH' else None


class MODPRO_OT_scatter(bpy.types.Operator):
    """Scatter on the active surface: live, no overlaps, only where the ground is flat enough"""
    bl_idname = "modpro.scatter"
    bl_label = "Scatter"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[('ROCKS', "Rocks", ""), ('PEBBLES', "Pebbles", ""), ('GRASS', "Grass", ""),
                              ('CUSTOM', "My Parts", "")])

    @classmethod
    def description(cls, context, props):
        return {'ROCKS': "Scatter rocks on the active surface (generated, every one different)",
                'PEBBLES': "Scatter small pebbles on the active surface",
                'GRASS': "Grow grass on the active surface, with wind (fewer tufts shown in the viewport)",
                'CUSTOM': "Scatter the other selected parts on the active surface (select them, then the surface)"
                }[props.kind]

    @classmethod
    def poll(cls, context):
        return _surface(context) is not None and context.mode == 'OBJECT'

    def execute(self, context):
        surf = _surface(context)
        coll = None
        if self.kind == 'CUSTOM':
            items = [o for o in context.selected_objects if o != surf]
            if not items:
                self.report({'WARNING'}, "Select the parts to scatter, then the surface last")
                return {'CANCELLED'}
            coll = bpy.data.collections.new(f"Scatter · {surf.name}")
            for o in items:
                coll.objects.link(o)
        m = add_scatter(context, surf, self.kind, coll)
        context.window_manager.modpro_ui.nature_active = surf.name + "/" + m.name
        if self.kind == 'GRASS' and context.scene.frame_end < 2:
            context.scene.frame_end = 250
        return {'FINISHED'}


class MODPRO_OT_fur(bpy.types.Operator):
    """Grow real hair strands on the active surface (render as hair)"""
    bl_idname = "modpro.fur"
    bl_label = "Hair / Fur"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[('FUR', "Fur", "Short dense fur"), ('HAIR', "Long Hair", "Long hair that droops"),
                                ('GRASS_HAIR', "Grass Strands", "Thin strands of grass as hair")])

    @classmethod
    def description(cls, context, props):
        return {'FUR': "Short, dense fur on the active surface", 'HAIR': "Long hair that falls with gravity",
                'GRASS_HAIR': "Fine grass strands (lighter than tufts)"}[props.preset]

    @classmethod
    def poll(cls, context):
        return _surface(context) is not None and context.mode == 'OBJECT'

    def execute(self, context):
        m = add_fur(context, _surface(context), self.preset)
        context.window_manager.modpro_ui.nature_active = m.id_data.name + "/" + m.name
        return {'FINISHED'}


class MODPRO_OT_nature_edit(bpy.types.Operator):
    """Nature actions"""
    bl_idname = "modpro.nature_edit"
    bl_label = "Nature"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", )
    owner: StringProperty(name="Owner", )
    action: EnumProperty(name="Action", items=[('RESEED', "New Look", ""), ('REMOVE', "Remove", ""), ('NEW_ROCKS', "New Rocks", "")])

    @classmethod
    def description(cls, context, props):
        return {'RESEED': "Shuffle: same settings, new random layout",
                'REMOVE': "Remove this scatter / hair from the surface",
                'NEW_ROCKS': "Generate a new set of rock shapes"}[props.action]

    def execute(self, context):
        surf = _surface(context)
        if self.action == 'NEW_ROCKS':
            c = bpy.data.collections.get("Mako Rocks")
            if c is not None:
                base = random.randint(0, 99999)
                for i, o in enumerate(list(c.objects)):
                    new = make_rock(o.name, base + i * 13)
                    o.data = new.data
                    bpy.data.objects.remove(new)
            return {'FINISHED'}
        owner = bpy.data.objects.get(self.owner) if self.owner else surf
        m = owner.modifiers.get(self.name) if owner is not None else None
        if m is None:
            return {'CANCELLED'}
        if self.action == 'RESEED':
            set_input(m, "Seed", random.randint(0, 99999))
            owner.update_tag()
        elif self.action == 'REMOVE':
            if owner.type == 'CURVES' and owner.get(FUR_KEY):
                data = owner.data
                bpy.data.objects.remove(owner)
                if data.users == 0:
                    bpy.data.hair_curves.remove(data)
            else:
                owner.modifiers.remove(m)
                owner.update_tag()
        return {'FINISHED'}


class MODPRO_OT_nature_open(bpy.types.Operator):
    """Show / hide this one's settings"""
    bl_idname = "modpro.nature_open"
    bl_label = "Open"
    bl_options = {'INTERNAL'}

    name: StringProperty()

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        ui.nature_active = "" if ui.nature_active == self.name else self.name
        return {'FINISHED'}


classes = (MODPRO_OT_scatter, MODPRO_OT_fur, MODPRO_OT_nature_edit, MODPRO_OT_nature_open)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
