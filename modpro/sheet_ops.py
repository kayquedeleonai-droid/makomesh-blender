"""Mako Sheet Rig: operators and keys.

' show/hide the sheet in the viewport under the mouse · Shift+' cycle depth (Behind / Depth / Over) ·
Ctrl+' open the split editor. The HUD pill (top-left of each viewport) has the same controls.
"""

import os

import bpy
from bpy.props import CollectionProperty, EnumProperty, FloatProperty, StringProperty
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ImportHelper
from mathutils import Vector
from mathutils.geometry import intersect_line_plane

from . import sheet as S

addon_keymaps = []


def _vd_area(context):
    return context.area if context.area is not None and context.area.type == 'VIEW_3D' else None


def _redraw_area(context):
    if context.area is not None:
        context.area.tag_redraw()
    S._redraw()


def pick_item(context, rv3d=None):
    """The view a click lands on: the one drawn in this viewport, else the one facing the viewer most."""
    sh = S.sheet_of(context.scene)
    rv3d = rv3d or context.region_data
    items = [it for it in sh.views if it.view != 'NONE']
    if not items:
        return None
    k = S.rv3d_view_key(context.scene, rv3d) if rv3d is not None else None
    for it in items:
        if it.view == k:
            return it
    if rv3d is None:
        return items[0]
    d = (rv3d.view_rotation @ Vector((0, 0, -1))).normalized()
    m = S.anchor_matrix(context.scene)
    return max(items, key=lambda it: -(m.to_3x3() @ S.BASIS[it.view][2]).normalized().dot(d))


def ray_hit(context, item, mx, my):
    region, rv3d = context.region, context.region_data
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
    p, n = S.view_plane(S.sheet_of(context.scene), item, S.anchor_matrix(context.scene))
    return intersect_line_plane(o, o + d, p, n)


# ---------------------------------------------------------------------------
# Add / open / remove / migrate
# ---------------------------------------------------------------------------

class MODPRO_OT_sheet_add(bpy.types.Operator, ImportHelper):
    """Add a model sheet: one picture with all the views (they are found and split for you), or one picture per
    view (front, side, top… in the file name). Lands at the 3D cursor; never selectable"""
    bl_idname = "modpro.sheet_add"
    bl_label = "Add Sheet"
    bl_options = {'REGISTER', 'UNDO'}

    filter_glob: StringProperty(default="*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp;*.tga;*.exr;*.hdr",
                                options={'HIDDEN'})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    open_editor: bpy.props.BoolProperty(name="Open the Split Editor", default=True)

    def execute(self, context):
        from .refs import guess_view
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] if self.files else []
        if not paths and self.filepath:
            paths = [self.filepath]
        paths = [p for p in paths if os.path.splitext(p)[1].lower() in S.IMAGE_EXT and os.path.isfile(p)]
        if not paths:
            self.report({'WARNING'}, "Pick image files")
            return {'CANCELLED'}
        imgs = [S.load_image(p) for p in paths]
        add_images(context, imgs, [guess_view(p, default='') for p in paths])
        sh = S.sheet_of(context.scene)
        self.report({'INFO'}, f"Model Sheet: {len([v for v in sh.views if v.view != 'NONE'])} views")
        if self.open_editor and len(imgs) == 1 and _vd_area(context) is not None:
            try:
                bpy.ops.modpro.sheet_edit('INVOKE_DEFAULT')
            except RuntimeError:
                pass
        return {'FINISHED'}


def add_images(context, imgs, names=None):
    """One image: a sheet split automatically. Several: one view per image (view from the file name)."""
    names = names or [''] * len(imgs)
    if len(imgs) == 1:
        return S.new_sheet(context, imgs[0])
    sh = S.new_sheet(context, imgs[0], detect_views=False)
    sh.views.clear()
    order = iter([v for v in ('FRONT', 'RIGHT', 'TOP', 'BACK', 'LEFT', 'BOTTOM')])
    used = set()
    for img, nm in zip(imgs, names):
        view = nm if nm and nm not in used else next((v for v in order if v not in used), 'NONE')
        used.add(view)
        it = sh.views.add()
        it.view = view
        if img is not sh.image:
            it.image = img
        w, h = img.size
        from . import sheet_detect as D
        boxes = D.detect_boxes(D.image_array(img))
        box = boxes[0] if len(boxes) == 1 else (0, 0, w, h)
        it.crop = (0, 0, w, h)
        it.bar_bottom, it.bar_top = float(box[1]), float(box[3])
        it.center = (box[0] + box[2]) / 2.0
        if sh.pack and img.packed_file is None and img.source == 'FILE':
            try:
                img.pack()
            except RuntimeError:
                pass
    sh.px_size = 0.0
    S.solve_alignment(sh)
    return sh


class MODPRO_OT_sheet_open(bpy.types.Operator):
    """Model Sheet: open the split editor (or add a sheet, or turn the old photo references into one)"""
    bl_idname = "modpro.sheet_open"
    bl_label = "Model Sheet"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        sh = S.sheet_of(context.scene)
        from .refs import references
        if sh.image is not None and len(sh.views):
            return bpy.ops.modpro.sheet_edit('INVOKE_DEFAULT')
        if references():
            n = S.migrate_refs(context)
            self.report({'INFO'}, f"Model Sheet: {n} old references converted")
            return {'FINISHED'}
        return bpy.ops.modpro.sheet_add('INVOKE_DEFAULT')

    def execute(self, context):
        return self.invoke(context, None)


class MODPRO_OT_sheet_migrate(bpy.types.Operator):
    """Turn the old photo references (image empties) into the model sheet: same places, same sizes"""
    bl_idname = "modpro.sheet_migrate"
    bl_label = "Convert References to Sheet"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = S.migrate_refs(context)
        if not n:
            self.report({'INFO'}, "No old references")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Model Sheet: {n} references converted")
        return {'FINISHED'}


class MODPRO_OT_sheet_remove(bpy.types.Operator):
    """Remove the model sheet (the meshes built on it stay where they are)"""
    bl_idname = "modpro.sheet_remove"
    bl_label = "Remove Sheet"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sh = S.sheet_of(context.scene)
        for o in S.built_on_sheet(context.scene):
            S.set_built_on_sheet(o, None, False)
        sh.views.clear()
        sh.image = None
        a = sh.anchor
        sh.anchor = None
        if a is not None:
            bpy.data.objects.remove(a)
        _redraw_area(context)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Show / hide, depth
# ---------------------------------------------------------------------------

def toggle_area(area):
    p = area.as_pointer()
    if p in S.hidden_areas:
        S.hidden_areas.discard(p)
        return True
    S.hidden_areas.add(p)
    return False


class MODPRO_OT_sheet_toggle(bpy.types.Operator):
    """Show / hide the model sheet in this viewport only (')"""
    bl_idname = "modpro.sheet_toggle"
    bl_label = "Show/Hide Sheet"

    @classmethod
    def poll(cls, context):
        return _vd_area(context) is not None and S.has_sheet(context.scene)

    def execute(self, context):
        sh = S.sheet_of(context.scene)
        if not sh.show:                      # hidden everywhere from the panel: bring it back here
            sh.show = True
            S.hidden_areas.discard(context.area.as_pointer())
        else:
            toggle_area(context.area)
        _redraw_area(context)
        return {'FINISHED'}


class MODPRO_OT_sheet_depth(bpy.types.Operator):
    """Sheet depth: Behind (never hides the model) · Depth (a card in space) · Over (on top, see-through). Shift+'"""
    bl_idname = "modpro.sheet_depth"
    bl_label = "Sheet Depth"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('CYCLE', "Cycle", "")] + S.DEPTH_ITEMS, default='CYCLE')

    @classmethod
    def poll(cls, context):
        return S.has_sheet(context.scene)

    def execute(self, context):
        sh = S.sheet_of(context.scene)
        if self.mode == 'CYCLE':
            keys = [d[0] for d in S.DEPTH_ITEMS]
            sh.depth_mode = keys[(keys.index(sh.depth_mode) + 1) % len(keys)]
        else:
            sh.depth_mode = self.mode
        self.report({'INFO'}, f"Sheet: {sh.depth_mode.title()}")
        _redraw_area(context)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Real scale (2 points), scale modes, bake, built on sheet
# ---------------------------------------------------------------------------

class MODPRO_OT_sheet_pick(bpy.types.Operator):
    """Click the two ends of something you know the size of on the sheet, then type its real length"""
    bl_idname = "modpro.sheet_pick"
    bl_label = "Sheet Real Scale"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _vd_area(context) is not None and S.has_sheet(context.scene)

    def invoke(self, context, event):
        from .refs import _draw_pick
        self.item_view = None
        self.points, self.hover = [], None
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_pick, (self, context), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Real scale: click 2 points of a known length on the sheet · Esc cancels")
        return {'RUNNING_MODAL'}

    def _hit(self, context, event):
        it = pick_item(context)
        if it is None:
            return None
        return ray_hit(context, it, event.mouse_region_x, event.mouse_region_y)

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self.hover = self._hit(context, event)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            p = self._hit(context, event)
            if p is None:
                return {'RUNNING_MODAL'}
            self.points.append(p)
            if len(self.points) == 2:
                self._end(context)
                ui = context.window_manager.modpro_ui
                ui.ref_p1, ui.ref_p2 = self.points[0], self.points[1]
                bpy.ops.modpro.sheet_real_scale('INVOKE_DEFAULT')
                return {'FINISHED'}
            context.area.tag_redraw()
        return {'RUNNING_MODAL'}


class MODPRO_OT_sheet_real_scale(bpy.types.Operator):
    """Type the real length between the two points you clicked: the sheet is scaled to match"""
    bl_idname = "modpro.sheet_real_scale"
    bl_label = "Sheet Real Length"
    bl_options = {'REGISTER', 'UNDO'}

    length: FloatProperty(name="Real Length", default=1.0, min=1e-6, subtype='DISTANCE', unit='LENGTH', precision=4)

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.length = (Vector(ui.ref_p2) - Vector(ui.ref_p1)).length or 1.0
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        if not S.real_scale(context, ui.ref_p1, ui.ref_p2, self.length):
            return {'CANCELLED'}
        from .measure import fmt
        self.report({'INFO'}, f"Model Sheet: scaled to {fmt(context.scene, self.length)}")
        return {'FINISHED'}


class MODPRO_OT_sheet_scale(bpy.types.Operator):
    """Scale the sheet. Sheet + Model: the rig scales around its origin (C: the 3D cursor) and the meshes built on
    the sheet follow. Sheet only (Alt): click a landmark (e.g. the feet), then only the picture scales around it.
    Move the mouse, type a number, Enter / click confirms, Esc cancels, M switches mode"""
    bl_idname = "modpro.sheet_scale"
    bl_label = "Sheet Scale"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('AUTO', "From the Sheet", "")] + S.SCALE_ITEMS, default='AUTO')

    @classmethod
    def poll(cls, context):
        return _vd_area(context) is not None and S.has_sheet(context.scene)

    def invoke(self, context, event):
        sh = S.sheet_of(context.scene)
        self.m = sh.scale_mode if self.mode == 'AUTO' else self.mode
        if event is not None and event.alt:
            self.m = 'SHEET_ONLY'
        a = S.ensure_anchor(context)
        self.base_anchor = (a.location.copy(), a.scale.copy())
        self.base_frame = (sh.frame_scale, tuple(sh.frame_offset))
        self.pivot_mode = 'ORIGIN'
        self.typed = ""
        self.k = 1.0
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.pivot = None
        self.phase = 'PICK' if self.m == 'SHEET_ONLY' else 'SCALE'
        if self.phase == 'SCALE':
            self._start(context, a.matrix_world.translation.copy())
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _start(self, context, pivot):
        self.pivot = Vector(pivot)
        p2 = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, self.pivot)
        self.p2 = Vector(p2) if p2 is not None else Vector((context.region.width / 2, context.region.height / 2))
        self.d0 = max((Vector(self.mouse) - self.p2).length, 20.0)
        self.phase = 'SCALE'

    def _status(self, context):
        mode = "Sheet + Model" if self.m == 'SHEET_MODEL' else "Sheet only"
        if self.phase == 'PICK':
            txt = f"{mode}: click the landmark to scale around (e.g. the feet) · M mode · Esc cancel"
        else:
            piv = "3D cursor" if self.pivot_mode == 'CURSOR' else "rig origin"
            txt = (f"{mode} ×{self.k:.4f}{(' [' + self.typed + ']') if self.typed else ''} · "
                   f"{'C pivot: ' + piv + ' · ' if self.m == 'SHEET_MODEL' else ''}M mode · Ctrl snap · "
                   f"type a factor · Enter/click confirm · Esc cancel")
        context.workspace.status_text_set(txt)

    def _restore(self, context):
        sh = S.sheet_of(context.scene)
        a = sh.anchor
        a.location, a.scale = self.base_anchor[0].copy(), self.base_anchor[1].copy()
        sh.frame_scale, sh.frame_offset = self.base_frame[0], self.base_frame[1]

    def apply_factor(self, context, k):
        self._restore(context)
        sh = S.sheet_of(context.scene)
        if self.m == 'SHEET_MODEL':
            S.scale_anchor(sh.anchor, k, self.pivot, self.base_anchor)
        else:
            context.view_layer.update()
            m = S.anchor_matrix(context.scene)
            S.scale_frame(sh, k, m.inverted() @ self.pivot)
        self.k = k
        _redraw_area(context)

    def modal(self, context, event):
        t, v = event.type, event.value
        if t in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if t in {'ESC', 'RIGHTMOUSE'} and v == 'PRESS':
            self._restore(context)
            context.workspace.status_text_set(None)
            _redraw_area(context)
            return {'CANCELLED'}
        if t == 'M' and v == 'PRESS':
            self._restore(context)
            self.m = 'SHEET_ONLY' if self.m == 'SHEET_MODEL' else 'SHEET_MODEL'
            S.sheet_of(context.scene).scale_mode = self.m
            if self.m == 'SHEET_ONLY':
                self.phase = 'PICK'
            else:
                self._start(context, S.sheet_of(context.scene).anchor.matrix_world.translation.copy())
            self._status(context)
            return {'RUNNING_MODAL'}
        if self.phase == 'PICK':
            if t == 'LEFTMOUSE' and v == 'PRESS':
                it = pick_item(context)
                p = ray_hit(context, it, event.mouse_region_x, event.mouse_region_y) if it is not None else None
                if p is not None:
                    self.mouse = (event.mouse_region_x, event.mouse_region_y + 60)
                    self._start(context, p)
                    self.mouse = (event.mouse_region_x, event.mouse_region_y)
                    self.d0 = 60.0
                    self._status(context)
            return {'RUNNING_MODAL'}
        if t == 'C' and v == 'PRESS' and self.m == 'SHEET_MODEL':
            self.pivot_mode = 'CURSOR' if self.pivot_mode == 'ORIGIN' else 'ORIGIN'
            self._restore(context)
            piv = context.scene.cursor.location.copy() if self.pivot_mode == 'CURSOR' else \
                Vector(self.base_anchor[0]) if S.sheet_of(context.scene).anchor.parent is None else \
                S.sheet_of(context.scene).anchor.matrix_world.translation.copy()
            self._start(context, piv)
            self._status(context)
            return {'RUNNING_MODAL'}
        if v == 'PRESS' and (t.startswith('NUMPAD_') or t in {'ZERO', 'ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX',
                                                               'SEVEN', 'EIGHT', 'NINE', 'PERIOD', 'BACK_SPACE'}):
            digits = {'ZERO': '0', 'ONE': '1', 'TWO': '2', 'THREE': '3', 'FOUR': '4', 'FIVE': '5', 'SIX': '6',
                      'SEVEN': '7', 'EIGHT': '8', 'NINE': '9', 'PERIOD': '.', 'NUMPAD_PERIOD': '.'}
            for i in range(10):
                digits[f'NUMPAD_{i}'] = str(i)
            if t == 'BACK_SPACE':
                self.typed = self.typed[:-1]
            elif t in digits:
                self.typed += digits[t]
            elif t == 'NUMPAD_ENTER':
                return self._confirm(context)
            try:
                k = float(self.typed)
                if k > 0:
                    self.apply_factor(context, k)
            except ValueError:
                pass
            self._status(context)
            return {'RUNNING_MODAL'}
        if t == 'MOUSEMOVE' and not self.typed:
            d = (Vector((event.mouse_region_x, event.mouse_region_y)) - self.p2).length
            k = max(d / self.d0, 1e-3)
            if event.ctrl:
                k = max(0.05, round(k * 20) / 20)
            elif event.shift:
                k = 1.0 + (k - 1.0) * 0.1
            self.apply_factor(context, k)
            self._status(context)
            return {'RUNNING_MODAL'}
        if (t == 'LEFTMOUSE' and v == 'PRESS') or (t in {'RET', 'NUMPAD_ENTER'} and v == 'PRESS'):
            return self._confirm(context)
        return {'RUNNING_MODAL'}

    def _confirm(self, context):
        context.workspace.status_text_set(None)
        self.report({'INFO'}, f"Sheet ×{self.k:.4f} ({'Sheet + Model' if self.m == 'SHEET_MODEL' else 'Sheet only'})")
        return {'FINISHED'}


class MODPRO_OT_sheet_bake_scale(bpy.types.Operator):
    """Apply the rig's scale to the meshes built on the sheet (their History and bevel widths follow); the rig
    goes back to scale 1 and the sheet keeps its size"""
    bl_idname = "modpro.sheet_bake_scale"
    bl_label = "Bake Sheet Scale"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        sh = S.sheet_of(context.scene)
        return sh is not None and sh.anchor is not None

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        k = S.bake_scale(context)
        self.report({'INFO'}, f"Sheet scale ×{k:.4f} baked into {len(S.built_on_sheet(context.scene))} meshes")
        return {'FINISHED'}


class MODPRO_OT_sheet_build_on(bpy.types.Operator):
    """Built on sheet: the selected meshes follow the sheet when it scales (Sheet + Model). Click again to free them"""
    bl_idname = "modpro.sheet_build_on"
    bl_label = "Built on Sheet"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return S.has_sheet(context.scene) and any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        a = S.ensure_anchor(context)
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        on = not all(o.get(S.BUILT_KEY) for o in objs)
        for o in objs:
            S.set_built_on_sheet(o, a, on)
        self.report({'INFO'}, f"{len(objs)} mesh{'es' if len(objs) != 1 else ''} "
                              f"{'built on the sheet' if on else 'freed from the sheet'}")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# HUD clicks
# ---------------------------------------------------------------------------

class MODPRO_OT_sheet_hud_click(bpy.types.Operator):
    """Sheet HUD"""
    bl_idname = "modpro.sheet_hud_click"
    bl_label = "Sheet HUD"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.region is not None \
            and context.region.type == 'WINDOW' and S.has_sheet(context.scene)

    def invoke(self, context, event):
        from . import sheet_draw as SD
        from . import sheet_editor as E
        if E.active_area[0] == context.area.as_pointer():
            return {'PASS_THROUGH'}
        if context.region.width < 220 or context.region.height < 120:
            return {'PASS_THROUGH'}
        items = SD.hud_items(context, context.area, context.region, context.region_data)
        mx, my = event.mouse_region_x, event.mouse_region_y
        hit = SD.hud_hit(items, mx, my)
        if hit is None:
            return {'PASS_THROUGH'}
        return self.act(context, hit, event)

    def act(self, context, hit, event=None):
        from . import sheet_draw as SD
        sh = S.sheet_of(context.scene)
        kind = hit[0]
        area = context.area
        if kind == "CHIP":
            p = area.as_pointer()
            if p in S.collapsed_areas:
                S.collapsed_areas.discard(p)
            else:
                S.collapsed_areas.add(p)
        elif kind == "EYE":
            if not sh.show:
                sh.show = True
                S.hidden_areas.discard(area.as_pointer())
            else:
                toggle_area(area)
        elif kind == "OPACITY":
            _k, x, y, w, h, _l = hit
            self.bar = (x, w)
            sh.opacity = min(1.0, max(0.0, (event.mouse_region_x - x) / w)) if event is not None else sh.opacity
            if event is not None:
                context.window_manager.modal_handler_add(self)
                SD._hover[context.region.as_pointer()] = "OPACITY"
                _redraw_area(context)
                return {'RUNNING_MODAL'}
        elif kind.startswith("DEPTH_"):
            sh.depth_mode = kind[6:]
        elif kind == "SCALE":
            if event is not None and event.ctrl:
                sh.scale_mode = 'SHEET_ONLY' if sh.scale_mode == 'SHEET_MODEL' else 'SHEET_MODEL'
            else:
                mode = 'SHEET_ONLY' if (event is not None and event.alt) else sh.scale_mode
                _redraw_area(context)
                return bpy.ops.modpro.sheet_scale('INVOKE_DEFAULT', mode=mode)
        elif kind in {"EDIT", "RESIDUAL"}:
            return bpy.ops.modpro.sheet_edit('INVOKE_DEFAULT')
        elif kind == "UNSCALED":
            return bpy.ops.modpro.sheet_pick('INVOKE_DEFAULT')
        _redraw_area(context)
        return {'FINISHED'}

    def modal(self, context, event):
        from . import sheet_draw as SD
        sh = S.sheet_of(context.scene)
        x, w = self.bar
        if event.type == 'MOUSEMOVE':
            sh.opacity = min(1.0, max(0.0, (event.mouse_region_x - x) / w))
            _redraw_area(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            SD._hover.pop(context.region.as_pointer(), None)
            _redraw_area(context)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'}:
            SD._hover.pop(context.region.as_pointer(), None)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_sheet_add, MODPRO_OT_sheet_open, MODPRO_OT_sheet_migrate, MODPRO_OT_sheet_remove,
           MODPRO_OT_sheet_toggle, MODPRO_OT_sheet_depth, MODPRO_OT_sheet_pick, MODPRO_OT_sheet_real_scale,
           MODPRO_OT_sheet_scale, MODPRO_OT_sheet_bake_scale, MODPRO_OT_sheet_build_on, MODPRO_OT_sheet_hud_click)


def add_keymaps():
    return          # 0.75: the Sheet Rig is out of the panel, so its ' keys don't take keys from Blender any more
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
    addon_keymaps.append((km, km.keymap_items.new(MODPRO_OT_sheet_toggle.bl_idname, 'QUOTE', 'PRESS')))
    addon_keymaps.append((km, km.keymap_items.new(MODPRO_OT_sheet_depth.bl_idname, 'QUOTE', 'PRESS', shift=True)))
    addon_keymaps.append((km, km.keymap_items.new("modpro.sheet_edit", 'QUOTE', 'PRESS', ctrl=True)))
    # HUD clicks: a miss passes the click on, so having it in several keymaps is harmless
    for name, space in (("3D View", 'VIEW_3D'), ("Object Mode", 'EMPTY'), ("Mesh", 'EMPTY')):
        km = kc.keymaps.new(name=name, space_type=space)
        for mod in ({}, {"alt": True}, {"ctrl": True}):
            addon_keymaps.append((km, km.keymap_items.new(MODPRO_OT_sheet_hud_click.bl_idname, 'LEFTMOUSE',
                                                          'PRESS', **mod)))


def remove_keymaps():
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymaps.clear()


@bpy.app.handlers.persistent
def _on_load(_dummy=None):
    S.hidden_areas.clear()
    S.collapsed_areas.clear()
    try:
        from . import sheet_draw as SD
        SD.clear_cache()
    except Exception:
        pass


def register():
    for c in classes:
        bpy.utils.register_class(c)
    try:
        add_keymaps()
    except Exception as e:
        print("Mako Sheet keys:", e)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    remove_keymaps()
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
