# Mako Mesh — Checks whether an object and its data can be edited (shared by poll and execute)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Can the add-on change this object / its data? Shared by the operators' poll and execute.

Linked (library) objects and library overrides whose mesh is still linked can't be edited:
operators must be greyed out with a reason instead of raising a Python error."""
def editable_reason(obj, data=True):
    """'' when obj (and its data) can be edited, else a short reason for the user."""
    if obj is None:
        return "Select a part first"
    if getattr(obj, "library", None) is not None:
        return "This part is linked from another file: make it local first (Object > Library Override / Make Local)"
    if data:
        d = getattr(obj, "data", None)
        if d is not None and (getattr(d, "library", None) is not None
                              or getattr(d, "override_library", None) is not None
                              or (hasattr(d, "is_editable") and not d.is_editable)):
            return "This part's data is linked from another file: make it local first (Object > Relations > Make Local)"
    if getattr(obj, "override_library", None) is not None and not getattr(obj, "is_editable", True):
        return "This part is a library override that can't be edited: make it local first"
    return ""


def poll_editable(cls, obj, data=True):
    """For poll(): True when editable, else sets the disabled reason (Blender 4.0+) and returns False."""
    why = editable_reason(obj, data)
    if why:
        try:
            cls.poll_message_set(why)
        except Exception:
            pass
        return False
    return True


def guard_poll(cls):
    """Class decorator: the operator is greyed out (with the reason as its tooltip) when the active object, or its
    data, is linked from a library and can't be edited. Its own poll() still runs after that."""
    own = cls.__dict__.get("poll")
    own_f = own.__func__ if isinstance(own, classmethod) else None

    def poll(c, context):
        o = getattr(context, "active_object", None)
        if o is not None and not poll_editable(c, o):
            return False
        return own_f(c, context) if own_f is not None else True

    cls.poll = classmethod(poll)
    return cls
