# Mako Mesh — Add-on entry point: loads every module and registers it with Blender
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako Mesh: fast hard-surface modeling in Blender.

The Mako panel floats in the 3D Viewport (toggle: Ctrl+Alt+Shift+Space); the classic panels are in the
sidebar (N) > "Mako" tab. Pie menu: Shift+Alt+A.
"""
import bpy

from . import icons, crease, props, history, tweak, operators, hs_tools, applymods, interactive, smooth, multicut, pipe, shape, loft, retopo, topology, origin, sculpt, hud, handles, live, snapalign, arrange, quaddraw, sim, sim_rigid, sim_fire, measure, refs, rig, nature, landscape, emboss, cable, edgetools, sweep, sdf, weld, section, vfillet, export, extras, support, uvbake, sorttools, blenddetail, panellines, library, themes, ui, panel, pie, marking
from . import bevels, duplicate, place, validate, looks, keymap_maya, weldtools, autosym, instantcut  # new tools (newtools.py)
from . import smart_inset
from . import sheet, sheet_draw, sheet_editor, sheet_ops  # Mako Sheet Rig
from . import softsel, qc_profiles, bridge, subdpreview, topoguard, decals  # Maya parity (newtools.py)
from . import palette, shortcuts_overlay, tour, favsets, profiles, histpreview  # onboarding & discoverability
from . import quadcage, topoguide  # Quad Cage + Topology Guide
from . import autoquads, patterns, bake, uvtools, autosave  # retopo + texturing pipeline
from . import fieldquads  # field-aligned quad layout (Quad Cage / Auto Quads)
from . import qdfill  # Quad Draw smart Shift fill (quad under the cursor)
from . import alignment  # the Align tab: align, centre on the world, stack, match rotation
from . import modalkeys, bevelwidth, smartmenu  # hard-surface: shared modal keys, Bevel Width, Smart Menu
from . import hsteps, drawcut, sharpen, chamfer, boolclean  # hard-surface: Draw Cutter, Sharpen, Chamfer/Fillet, Boolean Cleanup
from . import patternfill  # hard-surface: Pattern Fill (detail patterns as live cuts)
from . import cutsteps  # cuts and stencils as History steps, a round edge per cut
from . import detailstamp  # hard-surface: Detail Stamp (place one detail where you point)
from . import cutpass  # many cuts in one go, settled while nothing moves
from . import facegrid  # hard-surface: Face Grid (draw on a grid on the face, push and pull)
from . import stencillib  # hard-surface: Stencil Library (pictures of every stencil)
from . import ownstencils  # hard-surface: Save as Stencil (a grid drawing kept in the library)
from . import bakefinal  # hard-surface: Bake Final (everything live as one closed mesh)
from . import assets, hinge  # functional parts for the Library, parts that turn
from . import pivotarray  # hard-surface: Radial Array around a picked object
from . import plating  # hard-surface: Plating (a skin of panels in one cut)
from . import timelapse  # Timelapse: a picture after every action, and a video of them
from . import autodetail  # hard-surface: Tone, Edge Kit, Auto Panels
from . import surfacegrip  # hard-surface: Surface Grip (knurling as a material)
from . import blendunion  # hard-surface: Blend Union (fillet where parts meet)
from . import scatter  # Scatter tab: rocks, grass, bolts spread over a part, live in its History
from . import feedback  # Send Feedback dialog (GitHub issue / copy / e-mail; nothing sent automatically)
from . import histx, histfilm  # History 2: copy / paste / shared steps, recipes, the timeline

modules = (icons, crease, props, history, tweak, operators, hs_tools, applymods, interactive, smooth, multicut, pipe, shape, loft, retopo, topology, origin, sculpt, hud, handles, live, snapalign, arrange, quaddraw, sim, sim_rigid, sim_fire, measure, refs, rig, nature, landscape, emboss, cable, edgetools, sweep, sdf, weld, section, vfillet, export, extras, support, uvbake, sorttools, blenddetail, panellines, library, themes, ui, panel, pie, marking,
           bevels, duplicate, place, validate, looks, keymap_maya, weldtools, autosym, instantcut, smart_inset,
           sheet, sheet_draw, sheet_editor, sheet_ops,
           softsel, qc_profiles, bridge, subdpreview, topoguard, decals,
           palette, shortcuts_overlay, tour, favsets, profiles, histpreview,
           quadcage, topoguide,
           autoquads, patterns, bake, uvtools, autosave,
           hsteps, drawcut, sharpen, chamfer, boolclean, patternfill, cutsteps, cutpass, detailstamp, facegrid, stencillib, ownstencils, assets, hinge, pivotarray, plating, timelapse, autodetail, surfacegrip, blendunion, bakefinal, scatter,
           fieldquads, qdfill,
           feedback,
           modalkeys, bevelwidth, smartmenu, alignment,
           histx, histfilm)


def _safe_register_class(cls, _orig=[None]):
    """register_class that first clears a leftover class of the same name (an update that didn't unload
    the old version cleanly), so one leftover can't stop the rest of Mako from loading."""
    if getattr(cls, "is_registered", False):
        return                                  # this very class is already in: nothing to do
    if isinstance(cls, type) and issubclass(cls, bpy.types.Operator) and hasattr(cls, "modal"):
        modalkeys.pass_view_events(cls)         # trackpad / 3D-mouse navigation reaches the view in every tool
    try:
        _orig[0](cls)
    except ValueError:
        old = getattr(bpy.types, cls.__name__, None)
        if old is not None:
            try:
                bpy.utils.unregister_class(old)
            except RuntimeError:
                pass
        _orig[0](cls)


def register():
    import traceback
    orig = bpy.utils.register_class
    _safe_register_class.__defaults__[0][0] = orig
    bpy.utils.register_class = _safe_register_class
    try:
        for m in modules:
            try:
                m.register()
            except Exception:                 # one part failing mustn't take the panel down with it
                print(f"Mako: {m.__name__} failed to load")
                traceback.print_exc()
    finally:
        bpy.utils.register_class = orig


def unregister():
    import traceback
    try:                                      # a tool still running (an update installs while you work): end it
        modalkeys.stop_running()              # first, while its class and context still exist
    except Exception:
        traceback.print_exc()
    try:                                      # the settings backup, while the preferences still exist (the
        support.save_settings(force=True)     # preferences class goes before support's own unregister runs)
    except Exception:
        traceback.print_exc()
    for m in reversed(modules):
        try:
            m.unregister()
        except Exception:                     # unload everything we can, so an update starts clean
            print(f"Mako: {m.__name__} failed to unload")
            traceback.print_exc()
