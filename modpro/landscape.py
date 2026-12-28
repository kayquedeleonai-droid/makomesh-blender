# Mako Mesh — Landscape: procedural mountains, ocean and grass fields
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Landscape: mountains (live procedural terrain that colors itself), ocean (animated waves with foam) and grass
fields (grass only where it makes sense: flat, above the water, below the snow). Sizes in meters."""

from math import radians

import bpy
from bpy.props import EnumProperty, FloatProperty

from .nature import S, _math, _vmath, get_input, set_input

TERRAIN = "Mako Terrain"
TERRAIN_KEY = "modpro_terrain"
OCEAN_KEY = "modpro_ocean"
SPEED = "modpro_wave_speed"


def _sock(g, name, st, d=None, lo=None, hi=None, desc=None, sub=None):
    sk = g.interface.new_socket(name, in_out='INPUT', socket_type=st)
    if d is not None:
        sk.default_value = d
    if lo is not None and hasattr(sk, "min_value"):
        sk.min_value = lo
    if hi is not None and hasattr(sk, "max_value"):
        sk.max_value = hi
    if desc:
        sk.description = desc
    if sub:
        sk.subtype = sub
    return sk


def _smooth(g, x, a, b):
    """smoothstep(a, b, x) with a Map Range node."""
    n = g.nodes.new('ShaderNodeMapRange')
    n.interpolation_type = 'SMOOTHSTEP'
    n.clamp = True
    g.links.new(x, n.inputs["Value"])
    for k, v in (("From Min", a), ("From Max", b)):
        if isinstance(v, (int, float)):
            n.inputs[k].default_value = v
        else:
            g.links.new(v, n.inputs[k])
    n.inputs["To Min"].default_value = 0.0
    n.inputs["To Max"].default_value = 1.0
    return n.outputs["Result"]


def _store(g, geo, name, value):
    st = g.nodes.new('GeometryNodeStoreNamedAttribute')
    st.data_type = 'FLOAT'
    st.domain = 'POINT'
    g.links.new(geo, S(st.inputs, "Geometry"))
    S(st.inputs, "Name").default_value = name
    g.links.new(value, S(st.inputs, "Value"))
    return S(st.outputs, "Geometry")


def terrain_group():
    g = bpy.data.node_groups.get(TERRAIN)
    if g is not None:
        return g
    g = bpy.data.node_groups.new(TERRAIN, 'GeometryNodeTree')
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    _sock(g, "Size", 'NodeSocketFloat', 200.0, 1.0, 1e6, "Width of the land")
    _sock(g, "Height", 'NodeSocketFloat', 40.0, 0.0, 1e5, "Highest peaks")
    _sock(g, "Feature Size", 'NodeSocketFloat', 70.0, 0.1, 1e6, "Size of the hills / mountains")
    _sock(g, "Detail", 'NodeSocketFloat', 6.0, 0.0, 15.0, "Small bumps on the big shapes")
    _sock(g, "Roughness", 'NodeSocketFloat', 0.55, 0.0, 1.0, None)
    _sock(g, "Ridges", 'NodeSocketFloat', 0.0, 0.0, 1.0, "0 = rounded hills, 1 = sharp mountain ridges")
    _sock(g, "Sharpness", 'NodeSocketFloat', 1.5, 0.3, 5.0, "Higher = flatter valleys and steeper peaks")
    _sock(g, "Island", 'NodeSocketFloat', 0.0, 0.0, 1.0, "Edges go down under the sea")
    _sock(g, "Edge Fade", 'NodeSocketFloat', 0.12, 0.0, 1.0, "The land comes down to its base near the edges (no cut-off cliff)")
    _sock(g, "Sea Level", 'NodeSocketFloat', 0.0, -1e5, 1e5, "Sand below this + a little")
    _sock(g, "Snow Line", 'NodeSocketFloat', 0.75, 0.0, 2.0, "Snow above this part of the height (over 1 = none)")
    _sock(g, "Rock Slope", 'NodeSocketFloat', radians(35), 0.0, radians(90), "Bare rock where steeper", 'ANGLE')
    _sock(g, "Resolution", 'NodeSocketInt', 160, 2, 4000, "Points per side in the viewport")
    _sock(g, "Render Resolution", 'NodeSocketInt', 400, 2, 8000, "Points per side in the render")
    _sock(g, "Seed", 'NodeSocketFloat', 0.0, None, None, "Another landscape")
    _sock(g, "Material", 'NodeSocketMaterial')
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    I = lambda n: gi.outputs[n]

    isv = N.new('GeometryNodeIsViewport')
    res = N.new('GeometryNodeSwitch')
    res.input_type = 'INT'
    L.new(isv.outputs[0], S(res.inputs, "Switch"))
    L.new(I("Render Resolution"), S(res.inputs, "False"))
    L.new(I("Resolution"), S(res.inputs, "True"))
    grid = N.new('GeometryNodeMeshGrid')
    L.new(I("Size"), S(grid.inputs, "Size X"))
    L.new(I("Size"), S(grid.inputs, "Size Y"))
    L.new(S(res.outputs, "Output"), S(grid.inputs, "Vertices X"))
    L.new(S(res.outputs, "Output"), S(grid.inputs, "Vertices Y"))

    tri = N.new('GeometryNodeTriangulate')        # flat faces: the slope you see is the slope grass and rock use
    L.new(S(grid.outputs, "Mesh"), S(tri.inputs, "Mesh"))
    pos = N.new('GeometryNodeInputPosition')
    sc = _vmath(g, 'DIVIDE', pos.outputs[0])
    cf = N.new('ShaderNodeCombineXYZ')
    for k in "XYZ":
        L.new(I("Feature Size"), cf.inputs[k])
    L.new(cf.outputs[0], sc.inputs[1])
    nz = N.new('ShaderNodeTexNoise')
    nz.noise_dimensions = '4D'
    L.new(sc.outputs[0], S(nz.inputs, "Vector"))
    L.new(I("Seed"), S(nz.inputs, "W"))
    S(nz.inputs, "Scale").default_value = 1.0
    # no detail finer than the grid can show (it would only make jagged, twisted faces)
    cell = _math(g, 'DIVIDE', I("Size"), _math(g, 'MAXIMUM', S(res.outputs, "Output"), 2.0))
    max_det = _math(g, 'LOGARITHM', _math(g, 'DIVIDE', I("Feature Size"), _math(g, 'MULTIPLY', cell, 3.0)), 2.0)
    L.new(_math(g, 'MAXIMUM', _math(g, 'MINIMUM', I("Detail"), max_det), 0.0), S(nz.inputs, "Detail"))
    L.new(I("Roughness"), S(nz.inputs, "Roughness"))
    n = S(nz.outputs, "Fac") or S(nz.outputs, "Factor")     # identifier "Fac" in every version (named Factor in 5.0+)
    ns = _smooth(g, n, 0.18, 0.82)                     # spread the noise over 0..1
    # ridged: thin sharp crests where the noise crosses the middle, wide valleys elsewhere
    ridge = _math(g, 'SUBTRACT', 1.0, _math(g, 'ABSOLUTE', _math(g, 'SUBTRACT', _math(g, 'MULTIPLY', ns, 2.0), 1.0)))
    ridge = _math(g, 'POWER', ridge, 1.6)
    mixr = N.new('ShaderNodeMix')
    mixr.data_type = 'FLOAT'
    L.new(I("Ridges"), S(mixr.inputs, "Factor"))
    L.new(ns, S(mixr.inputs, "A"))
    L.new(ridge, S(mixr.inputs, "B"))
    h01 = _math(g, 'POWER', S(mixr.outputs, "Result"), I("Sharpness"))
    # island: fade to below the sea towards the edges
    sxy = N.new('ShaderNodeSeparateXYZ')
    L.new(pos.outputs[0], sxy.inputs[0])
    cxy = N.new('ShaderNodeCombineXYZ')
    L.new(sxy.outputs["X"], cxy.inputs["X"])
    L.new(sxy.outputs["Y"], cxy.inputs["Y"])
    dist = _math(g, 'DIVIDE', _vmath(g, 'LENGTH', cxy.outputs[0]).outputs["Value"], _math(g, 'MULTIPLY', I("Size"), 0.5))
    fall = _math(g, 'SUBTRACT', 1.0, _smooth(g, dist, 0.35, 0.95))
    keep = N.new('ShaderNodeMix')
    keep.data_type = 'FLOAT'
    L.new(I("Island"), S(keep.inputs, "Factor"))
    S(keep.inputs, "A").default_value = 1.0
    L.new(fall, S(keep.inputs, "B"))
    k = S(keep.outputs, "Result")
    h01 = _math(g, 'MULTIPLY', h01, k)
    # edge fade: square border comes down to the base
    ax = _math(g, 'ABSOLUTE', sxy.outputs["X"])
    ay = _math(g, 'ABSOLUTE', sxy.outputs["Y"])
    edge = _math(g, 'SUBTRACT', 0.5, _math(g, 'DIVIDE', _math(g, 'MAXIMUM', ax, ay), I("Size")))
    fw = _math(g, 'MAXIMUM', _math(g, 'MULTIPLY', I("Edge Fade"), 0.5), 1e-4)
    h01 = _math(g, 'MULTIPLY', h01, _smooth(g, edge, 0.0, fw))
    # the highest point is exactly "Height"
    stat = N.new('GeometryNodeAttributeStatistic')
    stat.data_type = 'FLOAT'
    stat.domain = 'POINT'
    L.new(S(tri.outputs, "Mesh"), S(stat.inputs, "Geometry"))
    L.new(h01, S(stat.inputs, "Attribute"))
    h01 = _math(g, 'DIVIDE', h01, _math(g, 'MAXIMUM', S(stat.outputs, "Max"), 1e-6))
    z = _math(g, 'MULTIPLY', h01, I("Height"))
    sink = _math(g, 'MULTIPLY', _math(g, 'MULTIPLY', _math(g, 'SUBTRACT', 1.0, k), I("Height")), -0.12)
    z = _math(g, 'ADD', _math(g, 'ADD', z, sink), I("Sea Level"))
    off = N.new('ShaderNodeCombineXYZ')
    L.new(z, off.inputs["Z"])
    setp = N.new('GeometryNodeSetPosition')
    L.new(S(tri.outputs, "Mesh"), S(setp.inputs, "Geometry"))
    L.new(off.outputs[0], S(setp.inputs, "Offset"))
    geo = S(setp.outputs, "Geometry")

    # masks for the material (and for grass): rock on steep slopes, snow high up, sand by the sea
    nrm = N.new('GeometryNodeInputNormal')
    nzs = N.new('ShaderNodeSeparateXYZ')
    L.new(S(nrm.outputs, "Normal"), nzs.inputs[0])
    cosr = _math(g, 'COSINE', I("Rock Slope"))
    rock = _math(g, 'SUBTRACT', 1.0, _smooth(g, nzs.outputs["Z"], _math(g, 'SUBTRACT', cosr, 0.06), _math(g, 'ADD', cosr, 0.04)))
    p2 = N.new('GeometryNodeInputPosition')
    pz = N.new('ShaderNodeSeparateXYZ')
    L.new(p2.outputs[0], pz.inputs[0])
    rel = _math(g, 'DIVIDE', _math(g, 'SUBTRACT', pz.outputs["Z"], I("Sea Level")), _math(g, 'MAXIMUM', I("Height"), 1e-6))
    snow = _math(g, 'MULTIPLY', _smooth(g, rel, _math(g, 'SUBTRACT', I("Snow Line"), 0.04), _math(g, 'ADD', I("Snow Line"), 0.04)),
                 _smooth(g, nzs.outputs["Z"], 0.28, 0.5))
    sand = _math(g, 'SUBTRACT', 1.0, _smooth(g, rel, 0.005, 0.03))
    sand = _math(g, 'MULTIPLY', sand, _math(g, 'MINIMUM', _math(g, 'MULTIPLY', I("Island"), 4.0), 1.0))   # beaches only by the sea
    geo = _store(g, geo, "rock", rock)
    geo = _store(g, geo, "snow", snow)
    geo = _store(g, geo, "sand", sand)
    geo = _store(g, geo, "height01", rel)
    ss = N.new('GeometryNodeSetShadeSmooth')
    L.new(geo, S(ss.inputs, "Geometry") or S(ss.inputs, "Mesh"))
    sm = N.new('GeometryNodeSetMaterial')
    L.new(ss.outputs[0], S(sm.inputs, "Geometry"))
    L.new(I("Material"), S(sm.inputs, "Material"))
    L.new(S(sm.outputs, "Geometry"), go.inputs[0])
    return g


def terrain_material():
    m = bpy.data.materials.get("Mako Terrain")
    if m is not None:
        return m
    m = bpy.data.materials.new("Mako Terrain")
    m.diffuse_color = (0.2, 0.3, 0.1, 1)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    L = nt.links

    def attr(name):
        a = nt.nodes.new('ShaderNodeAttribute')
        a.attribute_type = 'GEOMETRY'
        a.attribute_name = name
        return a.outputs["Fac"]

    def mix(fac, a, bcol):
        mx = nt.nodes.new('ShaderNodeMix')
        mx.data_type = 'RGBA'
        L.new(fac, mx.inputs["Factor"])
        for sock, v in ((mx.inputs[6], a), (mx.inputs[7], bcol)):
            if isinstance(v, tuple):
                sock.default_value = v
            else:
                L.new(v, sock)
        return mx.outputs[2]

    # grass varies with a large noise, then sand, rock and snow on top
    nz = nt.nodes.new('ShaderNodeTexNoise')
    nz.inputs["Scale"].default_value = 0.05
    tc = nt.nodes.new('ShaderNodeTexCoord')
    L.new(tc.outputs["Object"], nz.inputs["Vector"])
    grass = mix(nz.outputs["Fac"], (0.07, 0.16, 0.03, 1), (0.2, 0.26, 0.07, 1))
    c = mix(attr("sand"), grass, (0.62, 0.55, 0.38, 1))
    c = mix(attr("rock"), c, (0.25, 0.23, 0.21, 1))
    c = mix(attr("snow"), c, (0.92, 0.94, 0.97, 1))
    L.new(c, b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.85
    return m


TERRAIN_PRESETS = {
    'HILLS': {"Height": 14.0, "Feature Size": 120.0, "Detail": 4.0, "Roughness": 0.4, "Ridges": 0.0,
              "Sharpness": 1.1, "Island": 0.0, "Snow Line": 2.0},
    'MOUNTAINS': {"Height": 50.0, "Feature Size": 150.0, "Detail": 6.0, "Roughness": 0.48, "Ridges": 0.35,
                  "Sharpness": 1.6, "Island": 0.0, "Snow Line": 0.8},
    'ALPS': {"Height": 80.0, "Feature Size": 130.0, "Detail": 7.0, "Roughness": 0.52, "Ridges": 0.8,
             "Sharpness": 1.8, "Island": 0.0, "Snow Line": 0.6},
    'ISLAND': {"Height": 26.0, "Feature Size": 90.0, "Detail": 6.0, "Roughness": 0.45, "Ridges": 0.25,
               "Sharpness": 1.3, "Island": 1.0, "Snow Line": 2.0},
}


def is_terrain(obj):
    return obj is not None and obj.get(TERRAIN_KEY) is not None and terrain_mod(obj) is not None


def terrain_mod(obj):
    for m in getattr(obj, "modifiers", []):
        if m.type == 'NODES' and m.node_group is not None and m.node_group.name.split(".")[0] == TERRAIN:
            return m
    return None


def add_terrain(context, preset='MOUNTAINS', size=200.0, location=None):
    me = bpy.data.meshes.new("Terrain")
    obj = bpy.data.objects.new({"HILLS": "Hills", "MOUNTAINS": "Mountains", "ALPS": "Alps",
                                "ISLAND": "Island"}[preset], me)
    context.collection.objects.link(obj)
    obj.location = location if location is not None else context.scene.cursor.location
    obj[TERRAIN_KEY] = preset
    m = obj.modifiers.new("Terrain", 'NODES')
    m.node_group = terrain_group()
    set_input(m, "Size", size)
    for k, v in TERRAIN_PRESETS[preset].items():
        set_input(m, k, v)
    set_input(m, "Seed", float(hash(obj.name) % 1000) / 10.0)
    mat = terrain_material()
    set_input(m, "Material", mat)
    me.materials.append(mat)
    return obj


def terrain_info(obj):
    m = terrain_mod(obj)
    if m is None:
        return None
    return {k: get_input(m, k) for k in ("Size", "Height", "Sea Level", "Snow Line", "Island")}


# ---------------------------------------------------------------------------
# Ocean
# ---------------------------------------------------------------------------

TILE = 200

OCEAN_PRESETS = {
    # foam_coverage measured on a 200 m tile: CALM none, OCEAN ~3 % of the surface, STORM ~20 %
    'CALM': dict(wind_velocity=6.0, wave_scale=0.6, choppiness=0.4, foam_coverage=-3.0, speed=0.6),
    'OCEAN': dict(wind_velocity=15.0, wave_scale=1.0, choppiness=1.0, foam_coverage=-0.9, speed=1.0),
    'STORM': dict(wind_velocity=30.0, wave_scale=2.2, choppiness=1.6, foam_coverage=-1.0, speed=1.3),
}


def water_material():
    m = bpy.data.materials.get("Mako Water")
    if m is not None:
        return m
    m = bpy.data.materials.new("Mako Water")
    m.diffuse_color = (0.02, 0.15, 0.25, 1)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    out = next(n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL')
    b.inputs["Base Color"].default_value = (0.01, 0.07, 0.1, 1)
    b.inputs["Roughness"].default_value = 0.03
    b.inputs["IOR"].default_value = 1.333
    if "Transmission Weight" in b.inputs:
        b.inputs["Transmission Weight"].default_value = 1.0
    foam = nt.nodes.new('ShaderNodeAttribute')
    foam.attribute_type = 'GEOMETRY'
    foam.attribute_name = "foam"
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position = 0.4
    ramp.color_ramp.elements[1].position = 0.9
    ramp.color_ramp.elements[1].color = (0.85, 0.85, 0.85, 1)
    nt.links.new(foam.outputs["Fac"], ramp.inputs[0])
    white = nt.nodes.new('ShaderNodeBsdfPrincipled')
    white.inputs["Base Color"].default_value = (0.9, 0.93, 0.95, 1)
    white.inputs["Roughness"].default_value = 0.6
    mix = nt.nodes.new('ShaderNodeMixShader')
    nt.links.new(ramp.outputs["Color"], mix.inputs[0])
    nt.links.new(b.outputs[0], mix.inputs[1])
    nt.links.new(white.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    vol = nt.nodes.new('ShaderNodeVolumeAbsorption')
    vol.inputs["Color"].default_value = (0.2, 0.55, 0.6, 1)
    vol.inputs["Density"].default_value = 0.15
    nt.links.new(vol.outputs[0], out.inputs["Volume"])
    return m


def ocean_mod(obj):
    for m in getattr(obj, "modifiers", []):
        if m.type == 'OCEAN':
            return m
    return None


def is_ocean(obj):
    return obj is not None and obj.get(OCEAN_KEY) is not None and ocean_mod(obj) is not None


def add_ocean(context, preset='OCEAN', size=None, location=None, around=None):
    me = bpy.data.meshes.new("Ocean")
    obj = bpy.data.objects.new("Ocean", me)
    context.collection.objects.link(obj)
    span = size or 200.0
    if around is not None and is_terrain(around):
        info = terrain_info(around)
        span = info["Size"] * 3.0
        location = around.matrix_world.translation.copy()
        location.z += info["Sea Level"]
    obj.location = location if location is not None else context.scene.cursor.location
    obj[OCEAN_KEY] = preset
    m = obj.modifiers.new("Ocean", 'OCEAN')
    m.geometry_mode = 'GENERATE'
    m.size = 1.0
    # one 200 m tile repeated: foam and wave detail stay right whatever the size of the sea
    tiles = max(1, int(-(-span // TILE)))
    m.spatial_size = TILE
    m.repeat_x = m.repeat_y = tiles
    m.viewport_resolution = 7
    m.resolution = 12
    m.use_normals = True
    m.use_foam = True
    m.foam_layer_name = "foam"
    m.random_seed = 0
    p = OCEAN_PRESETS[preset]
    for k in ("wind_velocity", "wave_scale", "choppiness", "foam_coverage"):
        setattr(m, k, p[k])
    obj[SPEED] = p["speed"]
    obj.id_properties_ui(SPEED).update(min=0.0, max=10.0, description="How fast the waves move")
    fc = m.driver_add("time")
    d = fc.driver
    d.type = 'SCRIPTED'
    v = d.variables.new()
    v.name = "s"
    v.targets[0].id_type = 'OBJECT'
    v.targets[0].id = obj
    v.targets[0].data_path = f'["{SPEED}"]'
    d.expression = "frame / 24 * s"
    # tiles grow from the first one towards +X / +Y: keep the sea centred on the object
    for axis, prop in ((0, "repeat_x"), (1, "repeat_y")):
        fc = obj.driver_add("delta_location", axis)
        dd = fc.driver
        dd.type = 'SCRIPTED'
        for vname, path in (("r", f'modifiers["{m.name}"].{prop}'), ("t", f'modifiers["{m.name}"].spatial_size')):
            var = dd.variables.new()
            var.name = vname
            var.targets[0].id_type = 'OBJECT'
            var.targets[0].id = obj
            var.targets[0].data_path = path
        dd.expression = "-(r - 1) * t / 2"
    me.materials.append(water_material())
    if context.scene.frame_end <= 1:
        context.scene.frame_end = 250
    return obj


# ---------------------------------------------------------------------------
# Grass field
# ---------------------------------------------------------------------------

def add_field(context, surface):
    """Grass where it makes sense: on a terrain only on gentle slopes, above the beach and below the snow."""
    from . import nature as NT
    m = NT.add_scatter(context, surface, 'GRASS', name="Grass Field")
    if is_terrain(surface):
        big = terrain_info(surface)["Size"] * max(surface.scale.x, surface.scale.y)
    else:
        context.view_layer.update()
        big = max(surface.dimensions.x, surface.dimensions.y)
    NT.set_input(m, "Density", 60.0 if big > 50 else 300.0)
    NT.set_input(m, "Spacing", 0.08 if big > 50 else 0.03)
    NT.set_input(m, "Size Min", 1.0)
    NT.set_input(m, "Size Max", 1.8)
    NT.set_input(m, "Max Slope", radians(32))
    NT.set_input(m, "Viewport %", 0.015 if big > 50 else 0.3)
    if is_terrain(surface):
        info = terrain_info(surface)
        z0 = surface.matrix_world.translation.z
        if info["Island"] > 0.01:               # by the sea: no grass on the beach
            NT.set_input(m, "Min Height", z0 + info["Sea Level"] + info["Height"] * 0.03)
        if info["Snow Line"] < 1.5:
            NT.set_input(m, "Max Height", z0 + info["Sea Level"] + info["Height"] * (info["Snow Line"] - 0.06))
    return m


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODPRO_OT_terrain(bpy.types.Operator):
    """Procedural landscape at the 3D cursor. Live: height, size of the mountains, ridges, island, snow line…"""
    bl_idname = "modpro.terrain"
    bl_label = "Landscape"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[('HILLS', "Hills", "Soft green hills"), ('MOUNTAINS', "Mountains", "Mountains with rock and some snow"),
                                ('ALPS', "Alps", "Sharp snowy peaks"), ('ISLAND', "Island", "An island: edges go under the sea")])
    size: FloatProperty(name="Size", default=200.0, min=1.0, subtype='DISTANCE')

    @classmethod
    def description(cls, context, props):
        return {'HILLS': "Soft green hills", 'MOUNTAINS': "Mountains: grass below, rock on the slopes, snow on top",
                'ALPS': "Sharp ridges and snowy peaks", 'ISLAND': "An island with beaches (add an Ocean around it)"}[props.preset]

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        obj = add_terrain(context, self.preset, self.size)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {'FINISHED'}


class MODPRO_OT_ocean(bpy.types.Operator):
    """Ocean with animated waves and foam (around the active landscape if there is one). Press Play to see it move"""
    bl_idname = "modpro.ocean"
    bl_label = "Ocean"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[('CALM', "Calm", ""), ('OCEAN', "Ocean", ""), ('STORM', "Storm", "")])

    @classmethod
    def description(cls, context, props):
        return {'CALM': "Calm sea: small slow waves", 'OCEAN': "Open sea with some foam",
                'STORM': "Stormy sea: big choppy waves and lots of foam"}[props.preset]

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        act = context.active_object
        obj = add_ocean(context, self.preset, around=act if is_terrain(act) else None)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        return {'FINISHED'}


class MODPRO_OT_grass_field(bpy.types.Operator):
    """Grow a grass field on the active landscape or ground: only on gentle slopes, above the beach, below the snow"""
    bl_idname = "modpro.grass_field"
    bl_label = "Grass Field"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def execute(self, context):
        m = add_field(context, context.active_object)
        context.window_manager.modpro_ui.nature_active = context.active_object.name + "/" + m.name
        return {'FINISHED'}


classes = (MODPRO_OT_terrain, MODPRO_OT_ocean, MODPRO_OT_grass_field)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
