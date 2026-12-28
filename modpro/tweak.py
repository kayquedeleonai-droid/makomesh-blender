# Mako Mesh — Live adjust: edit the active History step
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Live adjust = edit the active History step (see history.py)."""

from . import geomops as G
from . import history

TWEAK_FIELDS = G.FIELDS


def start(context, op, **values):
    return history.add_step(context, op, **values)


def active(context):
    return history.active_step(context)


def is_valid(context):
    return active(context) is not None


def finish(context):
    obj = context.active_object
    if obj is not None and obj.type == 'MESH':
        obj.modpro_hist.active = -1


def register():
    pass


def unregister():
    pass
