"""Mako's bold face: Inter SemiBold (weight 600), a Latin subset instanced from the Inter that ships with Blender
(datafiles/fonts/Inter.woff2, SIL Open Font License 1.1, (c) The Inter Project Authors). Blender's own UI bold is
the variable Inter at a heavier weight, which Python's blf can't select, so the instance is carried here and
written to a cache file on first use. If anything fails, callers fall back to the regular face drawn twice."""
import base64
import hashlib
import os
import tempfile

DATA = (
    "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"
    "ccn6pKrGXt1dBgA="
)

_fid = [None]


def _path():
    raw = base64.b64decode(DATA)
    h = hashlib.sha1(raw).hexdigest()[:10]
    try:
        import bpy
        folder = bpy.utils.extension_path_user(__package__, path="", create=True)
    except Exception:
        folder = os.path.join(tempfile.gettempdir(), "mako")
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, f"inter_semibold_{h}.woff2")
    if not os.path.isfile(p) or os.path.getsize(p) != len(raw):
        with open(p + ".tmp", "wb") as f:
            f.write(raw)
        os.replace(p + ".tmp", p)
    return p


def font_id():
    """blf font id of the bold face, or -1 (not available: use the fallback). Loaded once."""
    if _fid[0] is None:
        _fid[0] = -1
        try:
            import bpy
            import blf
            if getattr(bpy.context.preferences.view, "font_path_ui", ""):
                return -1                    # a custom UI font: a bold Inter next to it would not match
            fid = blf.load(_path())
            _fid[0] = fid if fid is not None and fid >= 0 else -1
        except Exception:
            _fid[0] = -1
    return _fid[0]


def unload():
    if _fid[0] is not None and _fid[0] >= 0:
        try:
            import blf
            blf.unload(_path())
        except Exception:
            pass
    _fid[0] = None
