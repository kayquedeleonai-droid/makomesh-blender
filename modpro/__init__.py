"""Mako: modelagem rapida no Blender.

Painel em 3D Viewport > barra lateral (N) > aba "Mako".
Pie menu: Shift + Alt + A.
"""

from . import icons, crease, props, history, tweak, operators, hs_tools, applymods, interactive, smooth, multicut, pipe, shape, loft, retopo, topology, origin, sculpt, hud, handles, live, snapalign, quaddraw, sim, sim_rigid, sim_fire, measure, refs, rig, nature, landscape, emboss, cable, edgetools, sweep, sdf, weld, section, vfillet, export, extras, support, uvbake, sorttools, blenddetail, panellines, library, themes, ui, panel, pie, marking

modules = (icons, crease, props, history, tweak, operators, hs_tools, applymods, interactive, smooth, multicut, pipe, shape, loft, retopo, topology, origin, sculpt, hud, handles, live, snapalign, quaddraw, sim, sim_rigid, sim_fire, measure, refs, rig, nature, landscape, emboss, cable, edgetools, sweep, sdf, weld, section, vfillet, export, extras, support, uvbake, sorttools, blenddetail, panellines, library, themes, ui, panel, pie, marking)


def register():
    for m in modules:
        m.register()


def unregister():
    for m in reversed(modules):
        m.unregister()
