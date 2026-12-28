# Mako Mesh — Continuous (G2) rounded corners
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Continuous (G2) corners, the Apple-style rounded corner.

A plain fillet is a circular arc: where it meets the flat face its curvature jumps from 0 to 1/r at once (G1),
and a glossy surface shows that jump as a hard line in its reflection. A continuous corner is a superellipse:
its curvature starts at 0 on the flat face and grows smoothly to the middle of the corner (G2), so reflections
flow over the edge.

Measured on Blender's own bevel: profile 0.50 = circle (exponent 2, curvature jumps 0 -> 2),
profile 0.65 = superellipse exponent ~3.2 (curvature at the joint ~0). So:
  - Blender Bevel modifier / bmesh bevel: ``bevel_profile()`` gives the Shape value;
  - geometry Mako builds itself (Edge Cutter, UI corners, logo): ``EXPONENT`` and ``corner_point()``.
"""
import math
import bpy

G1_PROFILE, G2_PROFILE = 0.5, 0.65
G2_EXPONENT = 3.2


def _prefs():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None


def continuous():
    """True when new rounded corners should be continuous (G2): the add-on preference, on by default."""
    p = _prefs()
    return True if p is None else getattr(p, "corner_style", 'CONTINUOUS') == 'CONTINUOUS'


def bevel_profile(g2=None):
    """The Shape value for a Blender bevel: 0.65 (continuous) or 0.5 (circular)."""
    return G2_PROFILE if (continuous() if g2 is None else g2) else G1_PROFILE


def exponent(g2=True):
    return G2_EXPONENT if g2 else 2.0


def corner_point(t, n):
    """Point of a unit quarter superellipse, t in 0..1: (1,0) at t=0 to (0,1) at t=1.
    For an affine corner K + a*(1-x) + b*(1-y) this runs from the a-side tangent point to the b-side one."""
    th = t * math.pi / 2
    c, s = math.cos(th), math.sin(th)
    return c ** (2.0 / n), s ** (2.0 / n)


def curvature_profile(pts):
    """Discrete curvature (1/radius) at each inner point of a polyline: used by the tests."""
    out = []
    for i in range(1, len(pts) - 1):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[i + 1]
        A = math.hypot(bx - ax, by - ay); B = math.hypot(cx - bx, cy - by); C = math.hypot(cx - ax, cy - ay)
        area = abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2
        out.append(4 * area / (A * B * C) if A * B * C > 0 else 0.0)
    return out


def setup_bevel(mod, g2=None):
    """Give a Bevel modifier Mako's corner: continuous (Shape 0.65 + Sharp outer miter) or circular (0.5 + Arc).
    Tested in renders: a G2 profile with the Arc outer miter pinches where three bevels meet; with Sharp it
    stays clean."""
    g2 = continuous() if g2 is None else g2
    mod.profile = G2_PROFILE if g2 else G1_PROFILE
    try:
        mod.miter_outer = 'MITER_SHARP' if g2 else 'MITER_ARC'
    except (AttributeError, TypeError):
        pass
