"""Library (materials, parts, your own kits) + panel helpers: tool search, favourites, section focus."""

import json
import os

import bpy
from bpy_extras.io_utils import ExportHelper, ImportHelper
import bpy.utils.previews
from bpy.props import EnumProperty, IntProperty, StringProperty
from mathutils import Vector

LIB_DIR = os.path.join(os.path.dirname(__file__), "library")
_thumbs = None          # shipped thumbnails
_kit_thumbs = None      # user kit thumbnails (reloaded when kits change)
_kit_cache = []


# ---------------------------------------------------------------------------
# thumbnails
# ---------------------------------------------------------------------------

def thumb(name):
    if _thumbs is None:
        return 0
    if name not in _thumbs:
        path = os.path.join(LIB_DIR, name + ".png")
        if not os.path.isfile(path):
            return 0
        _thumbs.load(name, path, 'IMAGE')
    return _thumbs[name].icon_id


# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------

# key: (label, group, base colour, metallic, roughness, transmission, coat)
MATERIALS = {
    "white": ("White", 'SIMPLE', (0.85, 0.85, 0.85), 0, 0.5, 0, 0),
    "lightgray": ("Light Gray", 'SIMPLE', (0.45, 0.45, 0.46), 0, 0.5, 0, 0),
    "gray": ("Gray", 'SIMPLE', (0.18, 0.18, 0.19), 0, 0.5, 0, 0),
    "dark": ("Dark", 'SIMPLE', (0.05, 0.05, 0.055), 0, 0.5, 0, 0),
    "rubber": ("Rubber", 'SIMPLE', (0.03, 0.03, 0.03), 0, 0.85, 0, 0),
    "red": ("Red", 'PLASTIC', (0.7, 0.04, 0.03), 0, 0.25, 0, 1),
    "orange": ("Orange", 'PLASTIC', (0.9, 0.25, 0.02), 0, 0.25, 0, 1),
    "yellow": ("Yellow", 'PLASTIC', (0.9, 0.6, 0.02), 0, 0.25, 0, 1),
    "green": ("Green", 'PLASTIC', (0.08, 0.45, 0.08), 0, 0.25, 0, 1),
    "teal": ("Teal", 'PLASTIC', (0.02, 0.4, 0.38), 0, 0.25, 0, 1),
    "blue": ("Blue", 'PLASTIC', (0.03, 0.15, 0.7), 0, 0.25, 0, 1),
    "purple": ("Purple", 'PLASTIC', (0.3, 0.06, 0.55), 0, 0.25, 0, 1),
    "pink": ("Pink", 'PLASTIC', (0.85, 0.2, 0.4), 0, 0.25, 0, 1),
    "ceramic": ("Ceramic", 'PLASTIC', (0.9, 0.88, 0.84), 0, 0.08, 0, 1),
    "clay": ("Clay", 'PLASTIC', (0.6, 0.42, 0.32), 0, 0.9, 0, 0),
    "steel": ("Steel", 'METAL', (0.62, 0.62, 0.64), 1, 0.3, 0, 0),
    "chrome": ("Chrome", 'METAL', (0.9, 0.9, 0.92), 1, 0.05, 0, 0),
    "gold": ("Gold", 'METAL', (1.0, 0.72, 0.3), 1, 0.2, 0, 0),
    "copper": ("Copper", 'METAL', (0.95, 0.5, 0.32), 1, 0.25, 0, 0),
    "brass": ("Brass", 'METAL', (0.85, 0.68, 0.35), 1, 0.35, 0, 0),
    "gunmetal": ("Gunmetal", 'METAL', (0.22, 0.23, 0.25), 1, 0.35, 0, 0),
    "glass": ("Clear Glass", 'GLASS', (1, 1, 1), 0, 0.0, 1, 0),
    "glass_smoke": ("Smoked Glass", 'GLASS', (0.25, 0.25, 0.27), 0, 0.02, 1, 0),
    "glass_blue": ("Blue Glass", 'GLASS', (0.35, 0.6, 1.0), 0, 0.02, 1, 0),
    "glass_green": ("Green Glass", 'GLASS', (0.4, 0.9, 0.5), 0, 0.02, 1, 0),
}
WEAR_NODE, DIRT_NODE = "Mako Edge Wear", "Mako Dirt"


def make_material(key):
    """The library material (one per key, reused)."""
    label, group, col, metal, rough, trans, coat = MATERIALS[key]
    name = f"MP {label}"
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*col, 1)
    m.metallic, m.roughness = metal, rough
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*col, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    if trans:
        b.inputs["Transmission Weight"].default_value = trans
        b.inputs["IOR"].default_value = 1.45
    if coat and "Coat Weight" in b.inputs:
        b.inputs["Coat Weight"].default_value = coat
    if group in {'GLASS'}:
        return m
    # edge wear (convex edges show bare / lighter material) and dirt (darker in creases), both 0 = off
    L = nt.links
    wear = nt.nodes.new('ShaderNodeValue')
    wear.name = wear.label = WEAR_NODE
    wear.outputs[0].default_value = 0.0
    dirt = nt.nodes.new('ShaderNodeValue')
    dirt.name = dirt.label = DIRT_NODE
    dirt.outputs[0].default_value = 0.0
    ao_edge = nt.nodes.new('ShaderNodeAmbientOcclusion')       # inside = finds convex edges
    ao_edge.inside = True
    ao_edge.only_local = True
    ao_edge.inputs["Distance"].default_value = 0.02
    ao_dirt = nt.nodes.new('ShaderNodeAmbientOcclusion')
    ao_dirt.only_local = True
    ao_dirt.inputs["Distance"].default_value = 0.15
    edge = nt.nodes.new('ShaderNodeMath')
    edge.operation = 'SUBTRACT'
    edge.inputs[0].default_value = 1.0
    L.new(ao_edge.outputs["AO"], edge.inputs[1])
    edge_amt = nt.nodes.new('ShaderNodeMath')
    edge_amt.operation = 'MULTIPLY'
    edge_amt.use_clamp = True
    L.new(edge.outputs[0], edge_amt.inputs[0])
    m4 = nt.nodes.new('ShaderNodeMath')
    m4.operation = 'MULTIPLY'
    m4.inputs[1].default_value = 4.0
    L.new(wear.outputs[0], m4.inputs[0])
    L.new(m4.outputs[0], edge_amt.inputs[1])
    crev = nt.nodes.new('ShaderNodeMath')
    crev.operation = 'SUBTRACT'
    crev.inputs[0].default_value = 1.0
    L.new(ao_dirt.outputs["AO"], crev.inputs[1])
    dirt_amt = nt.nodes.new('ShaderNodeMath')
    dirt_amt.operation = 'MULTIPLY'
    dirt_amt.use_clamp = True
    L.new(crev.outputs[0], dirt_amt.inputs[0])
    L.new(dirt.outputs[0], dirt_amt.inputs[1])
    worn = nt.nodes.new('ShaderNodeMix')
    worn.data_type = 'RGBA'
    L.new(edge_amt.outputs[0], worn.inputs["Factor"])
    worn.inputs[6].default_value = (*col, 1)
    worn.inputs[7].default_value = (0.55, 0.55, 0.56, 1) if not metal else tuple(min(c * 1.25, 1) for c in col) + (1,)
    dirty = nt.nodes.new('ShaderNodeMix')
    dirty.data_type = 'RGBA'
    L.new(dirt_amt.outputs[0], dirty.inputs["Factor"])
    L.new(worn.outputs[2], dirty.inputs[6])
    dirty.inputs[7].default_value = (0.05, 0.04, 0.03, 1)
    L.new(dirty.outputs[2], b.inputs["Base Color"])
    rough_mix = nt.nodes.new('ShaderNodeMapRange')
    L.new(edge_amt.outputs[0], rough_mix.inputs["Value"])
    rough_mix.inputs["To Min"].default_value = rough
    rough_mix.inputs["To Max"].default_value = min(rough + 0.35, 1.0)
    L.new(rough_mix.outputs[0], b.inputs["Roughness"])
    return m


# the four families of the Library's materials (the A2 Library tab: one tile each, a drawer of swatches), with the
# swatch a family tile shows while the active part uses none of its materials
MAT_FAMILIES = (('SIMPLE', "Simple", "lightgray"), ('PLASTIC', "Plastic", "red"), ('METAL', "Metal", "steel"),
                ('GLASS', "Glass", "glass_blue"))


def material_key(mat):
    """The Library key of a material that is still the Library's ("MP Steel" with its node tree), else None. A
    material the user renamed, or rebuilt by hand, no longer counts."""
    if mat is None or not mat.name.startswith("MP "):
        return None
    for k, v in MATERIALS.items():
        if mat.name == "MP " + v[0]:
            if v[1] == 'GLASS':
                return k if mat.use_nodes and mat.node_tree is not None else None
            return k if library_material(mat) else None
    return None


def library_material(mat):
    return mat is not None and mat.use_nodes and mat.node_tree is not None and \
        mat.node_tree.nodes.get(WEAR_NODE) is not None


def assign(objs, mat, add_slot=False):
    n = 0
    for o in objs:
        if o.type not in {'MESH', 'CURVE', 'SURFACE', 'META', 'FONT'} or o.data is None:
            continue
        if add_slot or not o.material_slots:
            o.data.materials.append(mat)
            if add_slot and o.mode == 'EDIT' and o.type == 'MESH':
                o.active_material_index = len(o.material_slots) - 1
                bpy.ops.object.material_slot_assign()
        else:
            for s in o.material_slots:
                s.material = mat
        n += 1
    return n


class MODPRO_OT_lib_material(bpy.types.Operator):
    """Apply this material to the selected parts (Ctrl: add it as a new slot; in Edit Mode, to the selected faces)"""
    bl_idname = "modpro.lib_material"
    bl_label = "Apply Material"
    bl_options = {'REGISTER', 'UNDO'}

    key: StringProperty(name="Item", )
    add_slot: bpy.props.BoolProperty(name="New Slot", default=False)

    def invoke(self, context, event):
        self.add_slot = event.ctrl or context.mode == 'EDIT_MESH'
        return self.execute(context)

    def execute(self, context):
        if self.key not in MATERIALS:
            return {'CANCELLED'}
        mat = make_material(self.key)
        objs = context.selected_objects or ([context.active_object] if context.active_object else [])
        n = assign(objs, mat, self.add_slot)
        if n == 0:
            self.report({'WARNING'}, "Select the parts to paint")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{mat.name} on {n} part{'s' if n > 1 else ''}")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Parts
# ---------------------------------------------------------------------------

# key: (label, kind, params, metric parameters factory or None, group)
M_SIZES = [('M3', "M3", ""), ('M4', "M4", ""), ('M5', "M5", ""), ('M6', "M6", ""), ('M8', "M8", ""),
           ('M10', "M10", ""), ('M12', "M12", ""), ('M16', "M16", "")]


def _metric(kind, m):
    """Real ISO-ish sizes in meters for an M size."""
    d = m / 1000.0
    if kind == 'BOLT':
        return {"radius": d * 0.85, "height": d * 0.65, "minor_radius": d / 2}
    if kind == 'NUT':
        return {"radius": d * 0.85, "height": d * 0.8, "minor_radius": d / 2}
    if kind == 'RIVET':
        return {"radius": d * 0.9, "height": d * 0.6}
    return {}


PARTS = {
    "bolt_hex": ("Hex Bolt", 'BOLT', {"head_type": 'HEX', "shaft_length": 0.0}, True, 'FASTENERS'),
    "bolt_long": ("Hex Bolt (shaft)", 'BOLT', {"head_type": 'HEX'}, True, 'FASTENERS'),
    "bolt_round": ("Round Head", 'BOLT', {"head_type": 'ROUND', "shaft_length": 0.0}, True, 'FASTENERS'),
    "nut": ("Nut", 'NUT', {}, True, 'FASTENERS'),
    "rivet": ("Rivet", 'RIVET', {}, True, 'FASTENERS'),
    "vent": ("Vent", 'VENT', {}, False, 'DETAILS'),
    "slot": ("Slot", 'SLOT', {}, False, 'DETAILS'),
    "spring": ("Spring", 'SPRING', {}, False, 'DETAILS'),
    "cube": ("Block", 'CUBE', {}, False, 'SHAPES'),
    "cylinder": ("Cylinder", 'CYLINDER', {}, False, 'SHAPES'),
    "torus": ("Ring", 'TORUS', {}, False, 'SHAPES'),
}


_SIZE_ITEMS = [('PANEL', "Panel's Size", "The M size picked in the panel (Create › Parts, right-click a part)")] + \
    [(k, n, f"ISO {n}: a {k[1:]} mm thread") for k, n, _d in M_SIZES]
_HEAD_ITEMS = [('KEY', "As the Part", "The head of the chosen part (Hex Bolt: hex, Round Head: round)"),
               ('PANEL', "Panel's Choice", "The head picked in the panel (right-click Bolt in Create › Parts)"),
               ('HEX', "Hex", "A hex head, for a wrench"), ('ROUND', "Round", "A round (button) head")]
_SHAFT_ITEMS = [('KEY', "As the Part", "The shaft of the chosen part (only Hex Bolt (shaft) has one)"),
                ('PANEL', "Panel's Choice", "The shaft picked in the panel (right-click Bolt in Create › Parts)"),
                ('OFF', "No Shaft", "Only the head shows (it sits on the surface)"),
                ('ON', "With Shaft", "A threaded shaft 2.5 times the M size long")]
CREATE_PARTS = (("bolt_hex", "Bolt", "bolt"), ("nut", "Nut", "nut"), ("rivet", "Rivet", "rivet"),
                ("vent", "Vent", "vent"), ("slot", "Slot", "slot"), ("spring", "Spring", "spring"))
# the props Create's tiles call modpro.lib_part with: the Bolt follows the head / shaft picked in the panel
CREATE_PART_PROPS = {"bolt_hex": {"key": "bolt_hex", "head": 'PANEL', "shaft": 'PANEL'}}


def create_part_props(key):
    return dict(CREATE_PART_PROPS.get(key, {"key": key}))


class MODPRO_OT_lib_part(bpy.types.Operator):
    """Add this part on the selection / 3D cursor (fasteners use the M size when Real Scale is on; Size, Head and
    Shaft stay editable in Adjust Last Operation)"""
    bl_idname = "modpro.lib_part"
    bl_label = "Add Part"
    bl_options = {'REGISTER', 'UNDO'}

    key: StringProperty(name="Item", description="The part to add (bolt_hex, nut, rivet, vent, slot, spring…)")
    size: EnumProperty(name="Size", items=_SIZE_ITEMS, default='PANEL',
                       description="The metric size of a bolt, nut or rivet (used when Real Scale is on)")
    head: EnumProperty(name="Head", items=_HEAD_ITEMS, default='KEY', description="The bolt's head")
    shaft: EnumProperty(name="Shaft", items=_SHAFT_ITEMS, default='KEY', description="The bolt's threaded shaft")

    def _resolve(self, context):
        """PANEL / KEY become the concrete choice, so Adjust Last Operation shows (and redoes) what was made."""
        ui = context.window_manager.modpro_ui
        _label, kind, params, _metric_, _g = PARTS[self.key]
        if self.size == 'PANEL':
            self.size = ui.lib_m_size
        if kind != 'BOLT':
            return
        if self.head == 'PANEL':
            self.head = getattr(ui, "lib_bolt_head", 'HEX')
        elif self.head == 'KEY':
            self.head = params.get("head_type", 'HEX')
        if self.shaft == 'PANEL':
            self.shaft = 'ON' if getattr(ui, "lib_bolt_shaft", False) else 'OFF'
        elif self.shaft == 'KEY':
            self.shaft = 'ON' if "shaft_length" not in params else 'OFF'

    def draw(self, context):
        lay = self.layout
        _label, kind, _p, metric, _g = PARTS.get(self.key, (None, None, None, False, None))
        if metric:
            lay.prop(self, "size")
        if kind == 'BOLT':
            lay.prop(self, "head")
            lay.prop(self, "shaft")

    def execute(self, context):
        if self.key not in PARTS:
            return {'CANCELLED'}
        self._resolve(context)
        label, kind, params, metric, _g = PARTS[self.key]
        r = bpy.ops.modpro.add(kind=kind)
        if r != {'FINISHED'}:
            return r
        obj = context.active_object
        s = obj.modpro
        from .measure import real_unit
        vals = dict(params)
        real = bool(metric and real_unit(context.scene))
        m = int(self.size[1:]) if self.size[1:].isdigit() else 8
        if real:
            vals.update(_metric(kind, m))
        if kind == 'BOLT':
            vals["head_type"] = self.head
            if self.shaft == 'ON':
                vals["shaft_length"] = m / 1000.0 * 2.5 if real else s.height * 2.0
            else:
                vals["shaft_length"] = 0.0
            label = ("Hex Bolt" if self.head == 'HEX' else "Round Head") + (" (shaft)" if self.shaft == 'ON' else "")
        for k, v in vals.items():
            if hasattr(s, k):
                setattr(s, k, v)
        obj.name = label
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Kits: your own parts, saved to a folder outside the .blend
# ---------------------------------------------------------------------------

def kit_dir():
    try:
        path = bpy.utils.extension_path_user(__package__, path="kits", create=True)
    except (AttributeError, ValueError, RuntimeError):
        path = os.path.join(bpy.utils.user_resource('SCRIPTS', path="modpro_kits", create=True))
    os.makedirs(path, exist_ok=True)
    return path


def list_kits():
    d = kit_dir()
    return sorted(f[:-6] for f in os.listdir(d) if f.endswith(".blend"))


def kit_thumb(name):
    global _kit_thumbs
    if _kit_thumbs is None:
        return 0
    if name not in _kit_thumbs:
        p = os.path.join(kit_dir(), name + ".png")
        if not os.path.isfile(p):
            return 0
        _kit_thumbs.load(name, p, 'IMAGE')
    return _kit_thumbs[name].icon_id


def _reset_kit_thumbs():
    global _kit_thumbs
    if _kit_thumbs is not None:
        bpy.utils.previews.remove(_kit_thumbs)
    _kit_thumbs = bpy.utils.previews.new()


def _render_thumb(context, objs, path, size=128):
    """Workbench snapshot of the objects (their own scene, so the user's scene is untouched)."""
    scn = bpy.data.scenes.new("Mako Kit Thumb")
    try:
        for o in objs:
            scn.collection.objects.link(o)
        geo = [o for o in objs if o.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'CURVES'}] or objs
        pts = [o.matrix_world @ Vector(c) for o in geo for c in o.bound_box]
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        ctr, span = (lo + hi) / 2, max((hi - lo).length, 1e-4)
        cam = bpy.data.objects.new("Mako Thumb Cam", bpy.data.cameras.new("Mako Thumb Cam"))
        scn.collection.objects.link(cam)
        cam.data.type = 'ORTHO'
        cam.data.ortho_scale = span * 1.05
        d = Vector((1.0, -1.3, 0.9)).normalized()
        cam.location = ctr + d * span * 3
        cam.rotation_euler = (ctr - cam.location).to_track_quat('-Z', 'Y').to_euler()
        cam.data.clip_end = span * 10
        scn.camera = cam
        scn.render.engine = 'BLENDER_WORKBENCH'
        scn.display.shading.light = 'STUDIO'
        scn.display.shading.color_type = 'MATERIAL'
        scn.display.shading.show_cavity = True
        scn.render.film_transparent = True
        scn.render.resolution_x = scn.render.resolution_y = size
        scn.render.resolution_percentage = 100
        scn.render.filepath = path
        scn.render.image_settings.file_format = 'PNG'
        with context.temp_override(scene=scn):
            bpy.ops.render.render(write_still=True, scene=scn.name)
        bpy.data.objects.remove(cam)
        return os.path.isfile(path)
    except Exception as e:      # a thumbnail must never block saving the kit
        print("Mako kit thumbnail:", e)
        return False
    finally:
        bpy.data.scenes.remove(scn)


class MODPRO_OT_kit_save(bpy.types.Operator):
    """Save the selected parts as a kit in your own library (outside this file, available in every project)"""
    bl_idname = "modpro.kit_save"
    bl_label = "Save as Kit"
    bl_options = {'REGISTER'}

    name: StringProperty(name="Name", default="My Part")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def invoke(self, context, event):
        if context.active_object is not None:
            self.name = context.active_object.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        name = "".join(c for c in self.name.strip() if c.isalnum() or c in " _-") or "Kit"
        objs = list(context.selected_objects)
        ctr = sum((o.matrix_world.translation for o in objs), Vector()) / len(objs)
        base_z = min((o.matrix_world @ Vector(c)).z for o in objs for c in o.bound_box)
        for o in objs:
            o["modpro_kit_anchor"] = [ctr.x, ctr.y, base_z]
        path = os.path.join(kit_dir(), name + ".blend")
        data = set(objs)
        for o in objs:
            if o.data is not None:
                data.add(o.data)
            for s in o.material_slots:
                if s.material:
                    data.add(s.material)
        bpy.data.libraries.write(path, data, fake_user=True, compress=True)
        for o in objs:
            del o["modpro_kit_anchor"]
        _render_thumb(context, objs, os.path.join(kit_dir(), name + ".png"))
        _reset_kit_thumbs()
        self.report({'INFO'}, f"Kit '{name}' saved")
        return {'FINISHED'}


class MODPRO_OT_kit_add(bpy.types.Operator):
    """Add this kit at the 3D cursor"""
    bl_idname = "modpro.kit_add"
    bl_label = "Add Kit"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", )

    def execute(self, context):
        path = os.path.join(kit_dir(), self.name + ".blend")
        if not os.path.isfile(path):
            return {'CANCELLED'}
        with bpy.data.libraries.load(path, link=False) as (src, dst):
            dst.objects = list(src.objects)
        new = [o for o in dst.objects if o is not None]
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            o.select_set(False)
        cur = context.scene.cursor.location
        for o in new:
            context.collection.objects.link(o)
            a = o.get("modpro_kit_anchor")
            if a is not None and (o.parent is None or o.parent not in new):
                o.location = o.location - Vector(a) + cur
            if "modpro_kit_anchor" in o:
                del o["modpro_kit_anchor"]
            o.select_set(True)
        if new:
            context.view_layer.objects.active = new[0]
        return {'FINISHED'}


class MODPRO_OT_kit_remove(bpy.types.Operator):
    """Delete this kit from your library (its file and thumbnail)"""
    bl_idname = "modpro.kit_remove"
    bl_label = "Delete Kit"
    bl_options = {'REGISTER'}

    name: StringProperty(name="Name", )

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        for ext in (".blend", ".png", ".blend1"):
            p = os.path.join(kit_dir(), self.name + ext)
            if os.path.isfile(p):
                os.remove(p)
        _reset_kit_thumbs()
        return {'FINISHED'}


class MODPRO_OT_kit_rename(bpy.types.Operator):
    """Rename this kit in your library (its file and thumbnail)"""
    bl_idname = "modpro.kit_rename"
    bl_label = "Rename Kit"
    bl_options = {'REGISTER'}

    name: StringProperty(name="Kit", description="The kit to rename")
    new_name: StringProperty(name="New Name", description="The kit's new name")

    def invoke(self, context, event):
        self.new_name = self.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        new = "".join(c for c in self.new_name.strip() if c.isalnum() or c in " _-")
        d = kit_dir()
        if not new or not os.path.isfile(os.path.join(d, self.name + ".blend")):
            return {'CANCELLED'}
        if new == self.name:
            return {'FINISHED'}
        if os.path.isfile(os.path.join(d, new + ".blend")):
            self.report({'WARNING'}, f"A kit named '{new}' already exists")
            return {'CANCELLED'}
        for ext in (".blend", ".png"):
            p = os.path.join(d, self.name + ext)
            if os.path.isfile(p):
                os.rename(p, os.path.join(d, new + ext))
        _reset_kit_thumbs()
        self.report({'INFO'}, f"Kit renamed to '{new}'")
        return {'FINISHED'}


class MODPRO_OT_kit_folder(bpy.types.Operator):
    """Open the folder with your kits"""
    bl_idname = "modpro.kit_folder"
    bl_label = "Open Kits Folder"

    def execute(self, context):
        bpy.ops.wm.path_open(filepath=kit_dir())
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Tool registry: search + favourites
# ---------------------------------------------------------------------------

def registry():
    """[(key, label, section, icon, op idname, props)] for every Mako tool the search can run."""
    from . import ui as UI
    out, seen = [], set()
    hidden = set()

    def add(label, sec, ic, idname, props=None):
        key = idname + ("|" + json.dumps(props, sort_keys=True) if props else "")
        if key in seen:
            return
        seen.add(key)
        out.append((key, label, sec, ic, idname, props or {}))

    part_kinds = {PARTS[k][1] for k, _t, _i in CREATE_PARTS}
    for kind, text, ic in UI.MESH_BUTTONS + UI.DETAIL_BUTTONS:
        add(text, "Create", ic, "modpro.add", {"kind": kind})
        if kind in part_kinds:          # 0.79: Create › Parts adds them through lib_part (M sizes, head, shaft)
            hidden.add(fav_key("modpro.add", {"kind": kind}))
    for kind, text, ic in getattr(UI, "CURVE_BUTTONS", []):
        add(text + " Curve", "Curves", ic, "modpro.add", {"kind": kind})
    for idname, text, ic, props in UI.EDIT_TOOLS:
        add(text, "Edit", ic, idname, props)
    for key, text, ic in CREATE_PARTS:            # 0.79: the one home of the parts is Create › Parts
        add(text, "Create", ic, "modpro.lib_part", create_part_props(key))
    for key, (label, _k, _p, _m, _g) in PARTS.items():
        # the Library › Parts keys stay registered (old favorites and shortcuts keep running) but search shows
        # Create's Parts only: no duplicate Bolt / Block / Cylinder / Ring
        add(label, "Create", "lib_parts", "modpro.lib_part", {"key": key})
        if create_part_props(key) != {"key": key} or key not in {k for k, _t, _i in CREATE_PARTS}:
            hidden.add(fav_key("modpro.lib_part", {"key": key}))
    for key, (label, *_r) in MATERIALS.items():
        add("Material: " + label, "Library · Materials", "lib_materials", "modpro.lib_material", {"key": key})
    # every other ModPro operator that runs without settings
    for name in dir(bpy.ops.modpro):
        idname = "modpro." + name
        if any(e[4] == idname for e in out):
            continue
        try:
            rna = getattr(bpy.ops.modpro, name).get_rna_type()
        except (KeyError, AttributeError):
            continue
        if 'INTERNAL' in getattr(rna, "bl_options", set()) or name.startswith(("fav_", "tool_search", "focus_", "hud_", "tweak")):
            continue
        label = rna.name or name.replace("_", " ").title()
        add(label, "Mako", "search", idname)
    SEARCH_HIDDEN.clear()
    SEARCH_HIDDEN.update(hidden)
    return out


# keys the registry keeps for old favorites / shortcuts but search doesn't list (a newer tile does the same job)
SEARCH_HIDDEN = set()


_REG = []


def _reg():
    global _REG
    if not _REG:
        try:
            _OPOK.clear()           # a new registry: which tools exist is asked again
            _REG = registry()
        except Exception as e:
            print("Mako registry:", e)
            _REG = []
    return _REG


def run_entry(entry):
    _key, label, _sec, _ic, idname, props = entry[:6]
    mod, fn = idname.split(".")
    op = getattr(getattr(bpy.ops, mod), fn)
    try:
        return op('INVOKE_DEFAULT', **props)
    except RuntimeError as e:
        return str(e).split("\n")[-1] or "could not run"
    except AttributeError:          # a favorite / recent tool that a newer Mako no longer has (kept from before)
        return "not in this version of Mako (Ctrl+click the favorite to remove it)"
    except TypeError as e:          # ...or whose options changed
        return str(e).split("\n")[-1][:80] or "could not run"


_ITEMS = []


def _search_items(self, context):
    # Blender keeps only pointers to these strings: the list must stay alive (a new list each call shows garbage)
    global _ITEMS
    reg = _reg()
    reg = [e for e in reg if e[0] not in SEARCH_HIDDEN]
    if len(_ITEMS) != len(reg):
        _ITEMS = [(e[0], f"{e[1]}  ·  {e[2]}", "") for e in reg]
    return _ITEMS


def prefs(context):
    a = context.preferences.addons.get(__package__)
    return a.preferences if a is not None else None


FAV_MAX = 8
GHOST = "ghost"        # the 7th field of a favorite whose tool is not in this version (kept in its slot)


def _norm_item(it):
    """A stored favorite (a tool key, or a dict for tools the search doesn't list), or None (an empty slot)."""
    if isinstance(it, str) and it:
        return it
    if isinstance(it, dict) and isinstance(it.get("idname"), str) and it["idname"]:
        return it
    return None


def norm_slots(items):
    """Any saved favorites (the old compact list, or 8 fixed slots with holes) → exactly 8 slots (None: empty).
    The old list simply fills slots 1..n, so old settings load unchanged."""
    out = [_norm_item(i) for i in (items if isinstance(items, list) else [])[:FAV_MAX]]
    return out + [None] * (FAV_MAX - len(out))


def _trim(slots):
    slots = list(slots[:FAV_MAX])
    while slots and slots[-1] is None:
        slots.pop()
    return slots


def _fav_raw(context):
    """The stored favorites by slot (None: an empty slot), without empty slots at the end."""
    p = prefs(context)
    raw = getattr(p, "favorites", "") if p else ""
    try:
        items = json.loads(raw) if raw else []
    except ValueError:
        items = []
    return _trim(norm_slots(items))


def fav_key(idname, props):
    return idname + ("|" + json.dumps(props, sort_keys=True) if props else "")


# tools merged into another one: an old favourite of the first opens the second
FAV_ALIASES = {'modpro.step|{"op": "BRIDGE"}': "modpro.bridge"}     # Quick Bridge → Bridge (0.83)


def _split_key(key):
    idname, _sep, rest = key.partition("|")
    try:
        props = json.loads(rest) if rest else {}
    except ValueError:
        props = {}
    return idname, props if isinstance(props, dict) else {}


_OPOK = {}             # idname -> registered? (asked once per load of the add-on, never every frame)


def _op_ok(idname):
    v = _OPOK.get(idname)
    if v is None:
        v = _OPOK[idname] = _op_exists(idname)
    return v


def _pretty(idname, props):
    name = idname.split(".")[-1].replace("_", " ").strip().capitalize() or idname
    kind = props.get("kind") if isinstance(props, dict) else None
    return f"{name} ({str(kind).replace('_', ' ').lower()})" if isinstance(kind, str) else name


def is_ghost(e):
    return e is not None and len(e) > 6 and e[6] == GHOST


def _entry_of(item, by):
    """A stored favourite → registry-style entry; a tool this version doesn't have → a ghost entry (it keeps its
    slot: the keys after it don't move); None for an empty slot."""
    if item is None:
        return None
    if isinstance(item, str):
        e = by.get(item) or by.get(FAV_ALIASES.get(item, ""))
        if e is not None:
            return e
        idname, props = _split_key(item)
        label, sec, ic = _pretty(idname, props), "Mako", ""
    else:
        idname, props = item["idname"], item.get("props") or {}
        label = item.get("label") or _pretty(idname, props)
        sec, ic = item.get("section", "Mako"), item.get("icon") or ""
    e = (fav_key(idname, props), label, sec, ic, idname, props)
    return e if _op_ok(idname) else e + (GHOST,)


def fav_slots(context):
    """The 8 favorite slots: an entry, a ghost entry (is_ghost) or None (empty). Key n runs slot n."""
    by = {e[0]: e for e in _reg()}
    out, seen = [], set()
    for it in norm_slots(_fav_raw(context)):
        e = _entry_of(it, by)
        if e is not None and e[0] in seen:
            e = None                          # the same tool twice: the second slot is empty
        if e is not None:
            seen.add(e[0])
        out.append(e)
    return out


def favourites(context):
    """The favorites by slot, without the empty slots at the end: favourites()[i] is what key i + 1 runs (None:
    an empty slot, a ghost entry: a tool not in this version)."""
    return _trim(fav_slots(context))


def live_favourites(context):
    """Only the favorites that run (no empty slots, no ghosts)."""
    return [e for e in fav_slots(context) if e is not None and not is_ghost(e)]


def _item_of(entry, by):
    if entry is None:
        return None
    if entry[0] in by and not is_ghost(entry):
        return entry[0]
    _k, label, sec, ic, idname, props = entry[:6]
    return {"idname": idname, "props": props, "label": label, "icon": ic, "section": sec}


def _notify_favs():
    try:                                    # the favourites row changed: the panel's cached image is redrawn
        from . import panel as _P
        _P.invalidate()
        _P.hud.tag_redraw()
    except Exception:
        pass


def save_slots(context, items):
    """Writes the 8 slots as stored items (str / dict / None) exactly where they are."""
    p = prefs(context)
    if p is None:
        return
    p.favorites = json.dumps(_trim(norm_slots(list(items))))
    _notify_favs()


def _save_favs(context, keys):
    """Saves favourites given as keys, entries or None by slot (keys of tools the search doesn't list keep their
    details; ghosts keep what was stored)."""
    p = prefs(context)
    if p is None:
        return
    by = {e[0]: e for e in _reg()}
    cur = {e[0]: e for e in fav_slots(context) if e is not None}
    raw = {(_entry_of(i, by) or (None,))[0]: i for i in norm_slots(_fav_raw(context)) if i is not None}
    items = []
    for k in list(keys)[:FAV_MAX]:
        if k is None:
            items.append(None)
            continue
        e = k if isinstance(k, tuple) else (by.get(k) or cur.get(k))
        if e is None:
            items.append(None)
        elif is_ghost(e) and e[0] in raw:
            items.append(raw[e[0]])
        else:
            items.append(_item_of(e, by))
    save_slots(context, items)


def add_favourite(context, idname, props, label, icon="", section="Mako", index=None):
    """Adds (or moves) a tool to the favourites, at slot index if given (a tool or ghost there is replaced; a
    move swaps the two slots: no other key changes). Returns a short message."""
    props = dict(props or {})
    key = fav_key(idname, props)
    by = {e[0]: e for e in _reg()}
    entry = by.get(key) or (key, label, section, icon, idname, props)
    slots = fav_slots(context)
    keys = [e[0] if e is not None else None for e in slots]
    if key in keys:
        old = keys.index(key)
        if index is None or index == old:
            return f"{entry[1]} is already a favorite"
        j = max(0, min(index, FAV_MAX - 1))
        slots[old], slots[j] = slots[j], slots[old]
        _save_favs(context, slots)
        return f"{entry[1]} moved to {j + 1}"
    if index is None:
        free = [i for i, e in enumerate(slots) if e is None]
        if not free:
            return "8 favorites at most: drop it on one to replace it"
        i = free[0]
    else:
        i = max(0, min(index, FAV_MAX - 1))
    slots[i] = entry
    _save_favs(context, slots)
    return f"{entry[1]} is favorite {i + 1}"


def move_favourite(context, i, j):
    """Swaps slots i and j (the others keep their keys)."""
    slots = fav_slots(context)
    j = max(0, min(j, FAV_MAX - 1))
    if not (0 <= i < FAV_MAX) or i == j or slots[i] is None:
        return None
    e = slots[i]
    slots[i], slots[j] = slots[j], slots[i]
    _save_favs(context, slots)
    return f"{e[1]} moved to {j + 1}"


def clear_favourite(context, i):
    """Empties slot i (the keys after it don't move). Returns the entry that was there, or None."""
    slots = fav_slots(context)
    if not (0 <= i < FAV_MAX) or slots[i] is None:
        return None
    e = slots[i]
    slots[i] = None
    _save_favs(context, slots)
    return e


class MODPRO_OT_fav_save(bpy.types.Operator, ExportHelper):
    """Save your favorite tools to a file (to use them on another computer or keep sets)"""
    bl_idname = "modpro.fav_save"
    bl_label = "Save Favorites"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = "Mako Favorites.json"
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        items = _fav_raw(context)
        if not any(i is not None for i in items):
            self.report({'WARNING'}, "No favorites to save yet")
            return {'CANCELLED'}
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump({"mako_favorites": 1, "items": items}, f, indent=1)
        self.report({'INFO'}, f"{sum(1 for i in items if i is not None)} favorites saved")
        return {'FINISHED'}


class MODPRO_OT_fav_load(bpy.types.Operator, ImportHelper):
    """Load favorite tools from a file saved with Save Favorites"""
    bl_idname = "modpro.fav_load"
    bl_label = "Load Favorites"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})
    mode: EnumProperty(name="Mode", items=[('REPLACE', "Replace", "The file's favorites replace yours"),
                                           ('ADD', "Add", "Add the file's favorites after yours (up to 8)")],
                       default='REPLACE')

    def execute(self, context):
        try:
            with open(self.filepath, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Could not read the file: {e}")
            return {'CANCELLED'}
        items = data.get("items") if isinstance(data, dict) else data
        if isinstance(data, dict) and items is None and isinstance(data.get("sets"), dict) and data["sets"]:
            items = next(iter(data["sets"].values()))         # a sets file (v2): its first set
        if not isinstance(items, list):
            self.report({'ERROR'}, "This is not a Mako favorites file")
            return {'CANCELLED'}
        new = norm_slots(items)
        by = {e[0]: e for e in _reg()}
        ghosts = sum(1 for it in new if it is not None and is_ghost(_entry_of(it, by)))
        try:
            from . import favsets as FS
            FS.remember_undo(context)
        except Exception:
            pass
        if self.mode == 'ADD':
            cur = norm_slots(_fav_raw(context))
            have = {(_entry_of(i, by) or (None,))[0] for i in cur if i is not None}
            left = 0
            for it in new:
                if it is None or (_entry_of(it, by) or (None,))[0] in have:
                    continue
                free = [i for i, c in enumerate(cur) if c is None]
                if not free:
                    left += 1
                    continue
                cur[free[0]] = it
            new = cur
        else:
            left = max(0, len([i for i in items if _norm_item(i) is not None]) - FAV_MAX)
        save_slots(context, new)
        msg = f"{sum(1 for i in new if i is not None)} favorites loaded"
        if ghosts:
            msg += f" · {ghosts} not in this version"
        if left:
            msg += f" · {left} left out (8 at most)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


def _op_exists(idname):
    try:
        mod, fn = idname.split(".")
        getattr(getattr(bpy.ops, mod), fn).get_rna_type()
        return True
    except (ValueError, KeyError, AttributeError):
        return False


class MODPRO_OT_tool_search(bpy.types.Operator):
    """Search every Mako tool by name and run it"""
    bl_idname = "modpro.tool_search"
    bl_label = "Search Mako Tools"
    bl_property = "tool"

    tool: EnumProperty(items=_search_items)
    mode: EnumProperty(items=[('RUN', "Run", ""), ('FAV', "Add to Favorites", "")], default='RUN', options={'SKIP_SAVE'})

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        entry = next((e for e in _reg() if e[0] == self.tool), None)
        if entry is None:
            return {'CANCELLED'}
        if self.mode == 'FAV':
            slots = fav_slots(context)
            if entry[0] not in [e[0] for e in slots if e is not None]:
                if all(e is not None for e in slots):
                    self.report({'WARNING'}, "8 favorites at most: Ctrl+click one to remove it")
                    return {'CANCELLED'}
                add_favourite(context, entry[4], entry[5], entry[1], entry[3], entry[2])
            return {'FINISHED'}
        res = run_entry(entry)
        if isinstance(res, str):
            self.report({'WARNING'}, f"{entry[1]}: {res}")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_fav_run(bpy.types.Operator):
    """Run this favorite (Ctrl+click: remove it)"""
    bl_idname = "modpro.fav_run"
    bl_label = "Favorite"
    bl_options = {'INTERNAL'}

    index: IntProperty()

    @classmethod
    def description(cls, context, props):
        favs = fav_slots(context)
        if 0 <= props.index < len(favs) and favs[props.index] is not None:
            e = favs[props.index]
            if is_ghost(e):
                return f"{e[1]} is not in this version · Ctrl+click: clear"
            return f"{e[1]} ({e[2]}) · Ctrl+click: remove"
        return "Favorite"

    def invoke(self, context, event):
        favs = fav_slots(context)
        if not (0 <= self.index < len(favs)) or favs[self.index] is None:
            return {'CANCELLED'}
        if event.ctrl:
            clear_favourite(context, self.index)
            return {'FINISHED'}
        if is_ghost(favs[self.index]):
            self.report({'WARNING'}, f"{favs[self.index][1]} is not in this version")
            return {'CANCELLED'}
        res = run_entry(favs[self.index])
        if isinstance(res, str):
            self.report({'WARNING'}, f"{favs[self.index][1]}: {res}")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_focus_section(bpy.types.Operator):
    """Show only this section (click again: show all)"""
    bl_idname = "modpro.focus_section"
    bl_label = "Focus Section"
    bl_options = {'INTERNAL'}

    section: StringProperty()

    @classmethod
    def description(cls, context, props):
        from .icons import SECTIONS
        t = SECTIONS.get(props.section, (0, props.section))[1]
        return f"{t}: show only this section (click again to show all)"

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        ui.focus = "" if ui.focus == self.section else self.section
        for area in context.screen.areas if context.screen else []:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Black theme (the look of the ModPro concept), optional
# ---------------------------------------------------------------------------

def _set(obj, name, rgb, a=1.0):
    if not hasattr(obj, name):
        return
    cur = getattr(obj, name)
    try:
        setattr(obj, name, tuple(rgb)[:len(cur)] if len(cur) == 3 else (*rgb[:3], a))
    except (TypeError, ValueError, AttributeError):
        pass


def _hex(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))   # theme colours are sRGB


def apply_black_theme(theme):
    BG, PANEL, CARD, LINE = _hex("050506"), _hex("0d0e10"), _hex("1a1c20"), _hex("2c3036")
    TXT, MUTED, ACC = _hex("ececee"), _hex("9ea4ad"), _hex("4c8dff")
    ui = theme.user_interface
    for n in ("panel_back", "panel_sub_back"):
        _set(ui, n, PANEL)
    _set(ui, "panel_header", BG)
    _set(ui, "panel_outline", LINE)
    _set(ui, "panel_title", TXT)
    _set(ui, "panel_text", TXT)
    _set(ui, "editor_border", BG)
    for n in [p.identifier for p in ui.bl_rna.properties if p.identifier.startswith("wcol_")]:
        w = getattr(ui, n)
        _set(w, "inner", BG if n in {"wcol_box", "wcol_menu_back", "wcol_tooltip"} else CARD)
        _set(w, "inner_sel", ACC)
        _set(w, "outline", LINE)
        _set(w, "text", TXT if n != "wcol_box" else MUTED)
        _set(w, "text_sel", (1, 1, 1))
        if n in {"wcol_numslider", "wcol_progress"}:
            _set(w, "item", ACC)
        if hasattr(w, "show_shaded"):
            w.show_shaded = False
    for p in theme.bl_rna.properties:
        sp = getattr(getattr(theme, p.identifier, None), "space", None)
        if sp is None:
            continue
        _set(sp, "back", BG)
        _set(sp, "header", BG)
        _set(sp, "text", MUTED)
        _set(sp, "text_hi", TXT)
        g = getattr(sp, "gradients", None)
        if g is not None:
            _set(g, "high_gradient", _hex("1b1d21"))
            _set(g, "gradient", _hex("08090a"))


class MODPRO_OT_black_theme(bpy.types.Operator):
    """Black: Blender's interface in the black Mako look. Default: back to Blender's own theme (also undoes any theme change you made)"""
    bl_idname = "modpro.black_theme"
    bl_label = "Mako Black Theme"

    mode: EnumProperty(name="Mode", items=[('BLACK', "Black", ""), ('DEFAULT', "Default", "")], default='BLACK')

    def execute(self, context):
        bpy.ops.modpro.mako_theme(theme='DEFAULT' if self.mode == 'DEFAULT' else 'MONO')
        for w in context.window_manager.windows:
            for a in w.screen.areas:
                a.tag_redraw()
        return {'FINISHED'}


classes = (MODPRO_OT_black_theme, MODPRO_OT_lib_material, MODPRO_OT_lib_part, MODPRO_OT_kit_save, MODPRO_OT_kit_add, MODPRO_OT_kit_remove,
           MODPRO_OT_kit_rename, MODPRO_OT_kit_folder, MODPRO_OT_tool_search, MODPRO_OT_fav_run, MODPRO_OT_focus_section,
           MODPRO_OT_fav_save, MODPRO_OT_fav_load)


def register():
    global _thumbs
    _thumbs = bpy.utils.previews.new()
    _reset_kit_thumbs()
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    global _thumbs, _kit_thumbs, _REG, _ITEMS
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    for p in (_thumbs, _kit_thumbs):
        if p is not None:
            bpy.utils.previews.remove(p)
    _thumbs = _kit_thumbs = None
    _REG = []
    _ITEMS = []
