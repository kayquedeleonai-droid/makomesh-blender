"""Ajuste ao vivo = editar o passo ativo do historico (ver history.py)."""

from . import geomops as G
from . import history

TWEAK_TITLES = G.TITLES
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
