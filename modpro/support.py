# Mako Mesh — Bug report, update check and install, settings backup
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Support: bug report, update check / install, shortcuts screen.

- Bug report: system info + Mako's last errors, saved to a text file and copied to the clipboard,
  then the user's mail app opens (when a support e-mail is set) or the file's folder.
- Updates: the add-on reads a Blender extension repository index (index.json, made by tools/make_repo.py)
  or a tiny {"version", "url", "notes"} file. Only when Blender's "Allow Online Access" is on.
  A banner appears in the Mako panel; "Update" downloads the zip and installs it.
- Shortcuts: every Mako key in one list in the preferences, editable, plus the keys inside the tools.
"""
import os
import sys
import json
import time
import platform
import tempfile
import threading
import traceback
import urllib.error
import urllib.request
import bpy
from bpy.props import BoolProperty

UPDATE_URL_DEFAULT = "https://kayquedeleonai-droid.github.io/makomesh-blender/index.json"   # GitHub Pages (built by Actions)
SETTINGS_FILE = "mako_settings.json"

# ------------------------------------------------------------------ error log
_LOG = []


_timers = []        # every timer this module registered: unregister() removes the ones still pending


def _timer_add(fn, **kw):
    """bpy.app.timers.register that remembers fn, so disabling the add-on leaves no timer behind."""
    _timers[:] = [f for f in _timers if bpy.app.timers.is_registered(f)]
    _timers.append(fn)
    return bpy.app.timers.register(fn, **kw)


def _timers_clear():
    for f in _timers:
        try:
            if bpy.app.timers.is_registered(f):
                bpy.app.timers.unregister(f)
        except (ValueError, RuntimeError):
            pass
    _timers.clear()

def log_error(where, exc=None):
    """Keep the last Mako errors for the bug report."""
    msg = f"[{time.strftime('%H:%M:%S')}] {where}: {exc!r}" if exc is not None else f"[{time.strftime('%H:%M:%S')}] {where}"
    if exc is not None and exc.__traceback__ is not None:
        tb = "".join(traceback.format_tb(exc.__traceback__)[-3:])
        msg += "\n" + tb
    _LOG.append(msg)
    del _LOG[:-40]


def version_str():
    from . import panel
    return panel._version()


def vtuple(v):
    out = []
    for p in str(v).strip().lstrip("v").split("."):
        num = "".join(ch for ch in p if ch.isdigit())
        out.append(int(num) if num else 0)
    return tuple(out + [0] * (3 - len(out)))


def is_newer(v):
    """True only when v is strictly newer than the running Mako. An unknown running version (no manifest read)
    never makes an older release look like an update."""
    cur = version_str()
    if not v or not cur:
        return False
    return vtuple(v) > vtuple(cur)


# ------------------------------------------------------------------ bug report
def system_report(context):
    import gpu
    lines = ["Mako bug report", "=" * 40,
             f"Mako: {version_str()}",
             f"Blender: {bpy.app.version_string} ({bpy.app.build_hash.decode() if isinstance(bpy.app.build_hash, bytes) else bpy.app.build_hash})",
             f"System: {platform.system()} {platform.release()} · {platform.machine()}",
             f"Python: {sys.version.split()[0]}"]
    try:
        lines.append(f"GPU: {gpu.platform.renderer_get()} · {gpu.platform.version_get()} · {gpu.platform.backend_type_get()}")
    except Exception:
        lines.append("GPU: (not available)")
    prefs = context.preferences
    lines.append(f"UI scale: {prefs.system.ui_scale:.2f} · region overlap: {prefs.system.use_region_overlap}")
    lines.append(f"Mode: {context.mode} · engine: {context.scene.render.engine}")
    o = context.active_object
    if o is not None:
        lines.append(f"Active: {o.name} ({o.type})")
        if o.type == 'MESH':
            me = o.data
            lines.append(f"  mesh: {len(me.vertices)} verts, {len(me.polygons)} faces")
        mods = [f"{m.name} [{m.type}]" + ("" if m.show_viewport else " (off)") for m in o.modifiers]
        if mods:
            lines.append("  modifiers: " + ", ".join(mods))
        if hasattr(o, "modpro_hist") and len(o.modpro_hist.steps):
            lines.append("  history: " + ", ".join(st.name for st in o.modpro_hist.steps))
    lines.append(f"Scene: {len(context.scene.objects)} objects")
    addons = sorted(a.module for a in prefs.addons)
    lines.append("Add-ons: " + ", ".join(addons))
    lines.append("")
    lines.append("Last Mako errors:")
    lines += _LOG[-15:] if _LOG else ["(none)"]
    lines += ["", "What happened (steps to reproduce):", ""]
    return scrub("\n".join(lines))


def scrub(text):
    """No file paths into a report someone sends: the home folder becomes ~, the user name <user>, the add-on's
    and Blender's install folders a short tag."""
    import getpass
    import re
    reps = []
    for base, tag in ((os.path.dirname(os.path.abspath(__file__)), "<mako>"),
                      (os.path.dirname(bpy.app.binary_path or "") or "", "<blender>"),
                      (tempfile.gettempdir(), "<temp>"),
                      (os.path.expanduser("~"), "~")):
        if base and len(base) > 3:
            reps.append((base, tag))
            reps.append((base.replace("\\", "/"), tag))
    for base, tag in sorted(reps, key=lambda r: -len(r[0])):
        text = text.replace(base, tag)
    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USER") or os.environ.get("USERNAME") or ""
    if user and len(user) > 1:
        text = re.sub(r"(?<![A-Za-z0-9])" + re.escape(user) + r"(?![A-Za-z0-9])", "<user>", text)
    # any other absolute path left (another drive, a mounted volume): keep only the file name
    text = re.sub(r'(?:[A-Za-z]:\\|/)(?:[^\s"\'<>|:*?]+[\\/])+([^\s"\'<>|:*?\\/]+)', r"…/\1", text)
    return text


def report_path():
    return os.path.join(tempfile.gettempdir(), "Mako-bug-report.txt")


class MODPRO_OT_bug_report(bpy.types.Operator):
    """Report a bug: opens Mako's feedback dialog (you see everything before it leaves). Your system info and
Mako's last errors, without file paths or user names, are copied to the clipboard and saved as a text file so
you can paste them in"""
    bl_idname = "modpro.bug_report"
    bl_label = "Report a Bug"
    bl_options = {'REGISTER'}

    open_mail: BoolProperty(default=True, options={'SKIP_SAVE', 'HIDDEN'})

    def execute(self, context):
        txt = system_report(context)
        path = report_path()
        with open(path, "w", encoding="utf-8") as f:
            f.write(txt)
        try:
            context.window_manager.clipboard = txt
        except Exception:
            pass
        if self.open_mail:
            opened = False
            try:                                  # the feedback dialog: bug kind, the person writes what happened
                wm = context.window_manager
                f = getattr(wm, "modpro_feedback", None)
                if f is not None:
                    f.kind = 'BUG'
                if not bpy.app.background and context.window is not None:
                    bpy.ops.modpro.feedback('INVOKE_DEFAULT')
                    opened = True
            except Exception as ex:
                log_error("bug report: feedback dialog", ex)
            if not opened:
                from . import feedback
                email = feedback.feedback_email(context)
                if email and not bpy.app.background:
                    import urllib.parse
                    subject = urllib.parse.quote(f"Mako {version_str()} bug report")
                    body = urllib.parse.quote("Paste the report here (it is in your clipboard), then tell what "
                                              "happened.\n\n")
                    bpy.ops.wm.url_open(url=f"mailto:{email}?subject={subject}&body={body}")
        self.report({'INFO'}, "Bug report copied to the clipboard (no file paths or user names) · also saved as "
                    + os.path.basename(path) + " in your temp folder")
        return {'FINISHED'}


# ------------------------------------------------------------------ updates
update = {"state": "idle", "version": "", "url": "", "notes": "", "error": "", "checked": 0.0, "progress": 0.0}


def parse_index(data, current=None):
    """index.json of an extension repository, or {"version", "url", "notes"} -> (version, url, notes)."""
    if isinstance(data, dict) and "data" in data:
        best = None
        for e in data["data"]:
            if e.get("id") != "modpro":
                continue
            if best is None or vtuple(e.get("version", "0")) > vtuple(best.get("version", "0")):
                best = e
        if best is None:
            return None
        return best.get("version", ""), best.get("archive_url", ""), best.get("notes") or best.get("tagline", "")
    if isinstance(data, dict) and "version" in data:
        return data["version"], data.get("url", ""), data.get("notes", "")
    return None


def index_hash(data):
    """The expected SHA-256 (hex) of the newest Mako zip in an update file: the extension repository's
    "archive_hash" ("sha256:<hex>"), or "sha256" in the simple format. '' when the file gives none."""
    h = ""
    if isinstance(data, dict) and "data" in data:
        best = None
        for e in data["data"]:
            if e.get("id") != "modpro":
                continue
            if best is None or vtuple(e.get("version", "0")) > vtuple(best.get("version", "0")):
                best = e
        h = (best or {}).get("archive_hash", "") or ""
    elif isinstance(data, dict):
        h = data.get("archive_hash", "") or data.get("sha256", "") or ""
    h = str(h).strip().lower()
    if h.startswith("sha256:"):
        h = h[7:]
    return h if len(h) == 64 and all(c in "0123456789abcdef" for c in h) else ""


def file_sha256(path):
    import hashlib
    d = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            d.update(chunk)
    return d.hexdigest()


def verify_download(path, expected):
    """'' when the zip matches the checksum of the update file, else the reason not to install it."""
    if not expected:
        return "the update file gives no checksum (archive_hash) for this version"
    try:
        got = file_sha256(path)
    except OSError as ex:
        return f"couldn't read the download ({ex})"
    if got != expected:
        return "the download doesn't match the update file's checksum (damaged or not the official zip)"
    return ""


def _resolve(url, archive):
    if not archive:
        return ""
    if archive.startswith("./") or "://" not in archive:
        base = url.rsplit("/", 1)[0]
        return base + "/" + archive.lstrip("./")
    return archive


def _fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
        got = parse_index(data)
        if got is None:
            update.update(state="error", error="no Mako entry in the update file")
            return
        ver, archive, notes = got
        update["index_url"] = url
        update["sha256"] = index_hash(data)
        if is_newer(ver):
            update.update(state="available", version=ver, url=_resolve(url, archive), notes=notes or "")
        else:
            update.update(state="latest", version=ver)
        asked = update.pop("asked", False)
        auto = "auto" in update
        prev = update.pop("auto", None)
        # announce what the user asked for, and a new release found by the hourly check (once per version)
        update["announce"] = asked or (auto and update.get("state") == "available" and update.get("version") != prev)
    except Exception as ex:      # offline, bad URL: never bother the user
        update.update(state="error", error=str(ex)[:120])
    finally:
        update["checked"] = time.time()
        _timer_add(_redraw, first_interval=0.05)


def _redraw():
    try:
        from . import hud
        hud.tag_redraw()
    except Exception:
        pass
    return None


def update_url(context=None):
    from .marking import get_prefs
    p = get_prefs(context)
    return ((getattr(p, "update_url", "") if p else "") or UPDATE_URL_DEFAULT).strip()


def online_ok():
    return bool(getattr(bpy.app, "online_access", True))


def check(context=None, force=False):
    url = update_url(context)
    if not url or not online_ok():
        update["state"] = "off"
        return False
    if update["state"] == "checking":
        return False
    if not force and time.time() - update["checked"] < 6 * 3600:
        return False
    update["state"] = "checking"
    threading.Thread(target=_fetch, args=(url,), daemon=True).start()
    return True


CHECK_EVERY = 3600.0           # while Blender stays open, look again every hour (the panel shows what it finds)


def _startup_check():
    """At startup and then every hour: a release made while Blender is open is noticed without a click."""
    from .marking import get_prefs
    p = get_prefs()
    if p is not None and p.check_updates:
        before = update.get("version") if update.get("state") == "available" else None
        if check(force=True):
            update["auto"] = before         # _fetch compares: a new version found by itself is announced once
    return CHECK_EVERY


# ------------------------------------------------------------------ settings backup (survives updates)
# Blender forgets an add-on's preferences when it is removed or reinstalled. Mako keeps a copy of them (favorites,
# section order, theme, keys, everything in its preferences) in its own user folder, which updates don't touch,
# and puts them back when it starts with preferences that are not the ones it saved last.
_SKIP_PREFS = {"rna_type", "bl_idname", "settings_stamp"}
_KEEP_KEYS = ("updated_from", "updated_to", "favorite_sets")   # not preferences: a rewrite of the file keeps them
SETTINGS_PATHS = None          # tests point this somewhere else
_last_saved = None


def _settings_paths():
    if SETTINGS_PATHS:
        return list(SETTINGS_PATHS)
    out = []
    try:
        out.append(os.path.join(bpy.utils.extension_path_user(__package__, path="", create=True), SETTINGS_FILE))
    except Exception:
        pass
    try:
        out.append(os.path.join(bpy.utils.user_resource('CONFIG', path="mako", create=True), SETTINGS_FILE))
    except Exception:
        pass
    return out


def _prefs_values(p):
    vals = {}
    for prop in p.bl_rna.properties:
        n = prop.identifier
        if n in _SKIP_PREFS or prop.type in {'POINTER', 'COLLECTION'}:
            continue
        v = getattr(p, n, None)
        if hasattr(v, "__len__") and not isinstance(v, str):
            v = list(v)
        if isinstance(v, set):
            v = sorted(v)
        vals[n] = v
    return vals


def save_settings(context=None, force=False):
    """Writes the preferences to the backup file(s). Returns the path or None."""
    global _last_saved
    from .marking import get_prefs
    p = get_prefs(context)
    if p is None:
        return None
    vals = _prefs_values(p)
    if not force and vals == _last_saved:
        return None
    stamp = f"{time.time():.3f}"
    data = {"mako_settings": 1, "version": version_str(), "stamp": stamp, "prefs": vals}
    old = _read_raw() or {}
    for k in _KEEP_KEYS:        # an update in progress keeps its note; the favorite sets stay where they are
        if old.get(k):
            data[k] = old[k]
    written = None
    for path in _settings_paths():
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            written = written or path
        except OSError:
            pass
    if written:
        _last_saved = vals
        try:
            p.settings_stamp = stamp
        except AttributeError:
            pass
    return written


def _read_raw():
    """The settings file as it is (also one that holds only favorite sets so far), or None."""
    for path in _settings_paths():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            continue
    return None


def settings_get(key, default=None):
    """A value kept in the settings file beside the preferences (favorite sets): updates don't touch it."""
    data = _read_raw() or {}
    return data.get(key, default)


def settings_put(key, value):
    """Writes one key into the settings file(s), keeping everything else in them. True if one was written."""
    data = _read_raw() or {"mako_settings": 1}
    data[key] = value
    ok = False
    for path in _settings_paths():
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, path)
            ok = True
        except OSError:
            pass
    return ok


def load_settings_file():
    for path in _settings_paths():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("prefs"), dict):
                return data
        except (OSError, ValueError):
            continue
    return None


def restore_settings(context=None, force=False):
    """Puts the saved preferences back when the current ones aren't the ones saved last (a fresh install)."""
    global _last_saved
    from .marking import get_prefs
    p = get_prefs(context)
    data = load_settings_file()
    if p is None or data is None:
        return False
    if not force and getattr(p, "settings_stamp", "") == data.get("stamp"):
        _last_saved = _prefs_values(p)
        return False
    n = 0
    for k, v in data["prefs"].items():
        if k in _SKIP_PREFS or not hasattr(p, k):
            continue
        try:
            cur = getattr(p, k)
            if isinstance(cur, set):
                v = set(v)
            setattr(p, k, v)
            n += 1
        except (TypeError, ValueError, AttributeError):
            pass
    try:
        p.settings_stamp = data.get("stamp", "")
    except AttributeError:
        pass
    _last_saved = _prefs_values(p)
    try:
        from . import themes as TH, panel as P
        key = TH.saved_theme(context)
        P.set_palette(TH.panel_palette(key))
    except Exception:
        pass
    print(f"Mako: {n} settings restored from {data.get('version', '?')}")
    return True


def _settings_tick():
    try:
        save_settings()
    except Exception as e:
        log_error("settings backup", e)
    return 30.0


def _settings_start():
    try:
        restore_settings()
    except Exception as e:
        log_error("settings restore", e)
    _timer_add(_settings_tick, first_interval=5.0, persistent=True)
    return None


class MODPRO_OT_check_update(bpy.types.Operator):
    """Look for a newer Mako now (needs Blender's Allow Online Access)"""
    bl_idname = "modpro.check_update"
    bl_label = "Check for Updates"

    def execute(self, context):
        if not update_url(context):
            self.report({'WARNING'}, "No update address set (Preferences → Mako → Support)")
            return {'CANCELLED'}
        if not online_ok():
            self.report({'WARNING'}, "Turn on Allow Online Access (Preferences → System → Network)")
            return {'CANCELLED'}
        update["asked"] = True
        check(context, force=True)
        self.report({'INFO'}, "Checking for updates…")
        return {'FINISHED'}


_dl = {"thread": None, "path": "", "error": "", "done": False}


def _download(url, path):
    """Fetch the zip. If that address is gone (a newer version was published since the check), look at the
    update file again and take the newest, then the 'latest' zip next to it."""
    idx = update.get("index_url", "")
    try:
        try:
            _download_one(url, path)
            return
        except urllib.error.HTTPError as ex:
            if ex.code not in (403, 404, 410) or not idx:
                raise
        fresh = None
        try:
            with urllib.request.urlopen(idx, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
                got = parse_index(data)
            if got and got[1]:
                fresh = _resolve(idx, got[1])
                update["version"] = got[0] or update.get("version", "")
                update["sha256"] = index_hash(data)
        except Exception:
            pass
        if fresh and fresh != url:
            try:
                _download_one(fresh, path)
                return
            except urllib.error.HTTPError:
                pass
        _download_one(idx.rsplit("/", 1)[0] + "/Mako-Mesh-latest.zip", path)
    except Exception as ex:
        _dl["error"] = str(ex)[:160]
    finally:
        _dl["done"] = True


def _download_one(url, path):
    if True:
        with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total:
                    update["progress"] = min(0.97, got / total)
        update["progress"] = 1.0


def _install_step():
    """Main-thread follow-up of the download: install once the zip is here (Blender's API isn't thread safe)."""
    if not _dl["done"]:
        return 0.1
    if _dl["error"]:
        update.update(state="available", error=_dl["error"])
        _note(f"Download failed: {_dl['error']}")
        return None
    if update.get("state") != "installing":
        update["state"] = "installing"          # one more frame so the card can say "Installing…"
        _redraw()
        return 0.25
    path = _dl["path"]
    bad = verify_download(path, update.get("sha256", ""))
    if bad:
        update.update(state="available", error="Not installed: " + bad)
        _note(f"Update not installed: {bad}. Nothing was changed; download Mako from your Superhive library instead")
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    _mark_updated(version_str(), update.get("version", ""))
    pkg_before = sys.modules.get(__package__)
    try:
        res = bpy.ops.extensions.package_install_files(filepath=path, repo='user_default', enable_on_install=True,
                                                       overwrite=True)
    except Exception as ex:
        update.update(state="available", error=str(ex)[:160])
        _mark_updated("", "")
        _note(f"Install failed: {ex} · the zip is at {path}")
        return None
    if 'FINISHED' not in res or sys.modules.get(__package__) is pkg_before:
        # Blender refused the zip (it says why in the console): it still answers FINISHED, but a real install
        # always swaps the add-on (this module is then the old one, no longer in sys.modules)
        update.update(state="available", error="Blender could not install the download")
        _mark_updated("", "")
        _note(f"Update not installed: Blender could not install the download · the zip is at {path}")
        return None
    # the new version is now loaded (this module is the old one): it shows the "updated" card itself
    update["state"] = "installed"
    _redraw()
    return None


def _note(msg):
    try:
        from . import panel as P
        P.toast(msg, area=None)         # from the updater, not from one viewport: every viewport shows it
        P.invalidate()
    except Exception:
        pass
    print("Mako update:", msg)


def _mark_updated(old, new, seen=None):
    """Tells the new version (through the settings file) that it was just installed by an update.
    seen: the version that has now shown its "updated" card (so it isn't shown again on the next start)."""
    data = load_settings_file() or {"mako_settings": 1, "prefs": {}}
    data["updated_from"], data["updated_to"] = old, new
    if seen:
        data["version"] = seen
    for p in _settings_paths():
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
        except OSError:
            pass


ANY_UPDATE = [not bpy.app.background]   # also notice updates made by Blender (Extensions, drag and drop)


def take_updated_flag():
    """(from, to) when this version starts right after an update; cleared once read. The in-app updater leaves
    a note; an update through Blender's Extensions / Install from Disk is told by the version the settings
    backup was last written by (older than this one)."""
    data = load_settings_file()
    cur = version_str()
    if not data or not cur:
        return None
    if data.get("updated_to"):
        if data.get("updated_from") and vtuple(data["updated_from"]) == vtuple(cur):
            return None                 # still the version that started the update (not installed yet)
        # the zip installed may carry another number than the update file said (its "latest" fallback): the
        # card names the version really running, and the note is cleared either way (it never lingers)
        got = (data.get("updated_from", ""), cur)
        _mark_updated("", "", seen=cur)
        return got
    prev = str(data.get("version", "") or "")
    if ANY_UPDATE[0] and prev and vtuple(prev) < vtuple(cur):
        _mark_updated("", "", seen=cur)
        return (prev, cur)
    return None


def busy():
    return update.get("state") in {"downloading", "installing"}


def reset_progress():
    """Put the update indicator back to idle. A freshly (re)loaded module can never really be mid
    download / install / check, so such a state can only be a leftover of the module that ran before an
    in-session update reloaded Mako mid-animation: if it is not cleared, the header keeps drawing a full
    progress hairline and a spinning dial for good. Called on register and when the new version confirms
    it was just updated."""
    if update.get("state") in {"downloading", "installing", "checking", "installed"}:
        update["state"] = "idle"
    update["progress"] = 0.0
    _dl.update(done=False, error="")


class MODPRO_OT_update_install(bpy.types.Operator):
    """Download the new Mako and install it over this one. Your favorites, theme and settings are kept"""
    bl_idname = "modpro.update_install"
    bl_label = "Update Mako"

    confirm: bpy.props.BoolProperty(default=True, options={'SKIP_SAVE', 'HIDDEN'},
                                    description="Ask before installing (the panel's update card already asked)")

    def invoke(self, context, event):
        if not self.confirm:                    # Update Now on the panel's card: that card was the question
            return self.execute(context)
        return context.window_manager.invoke_confirm(
            self, event, title=f"Update Mako to {update['version']}?",
            message="It downloads and installs the new version. Your settings are kept.", confirm_text="Update")

    def execute(self, context):
        url = update.get("url", "")
        if busy():
            return {'CANCELLED'}
        if not url:
            self.report({'ERROR'}, "No download address in the update file")
            return {'CANCELLED'}
        if not url.lower().endswith(".zip"):
            bpy.ops.wm.url_open(url=url)       # a product page: let the user download it
            return {'FINISHED'}
        save_settings(context, force=True)     # the new version puts them back when it starts
        path = os.path.join(tempfile.gettempdir(), f"Mako-{update['version']}.zip")
        _dl.update(path=path, error="", done=False)
        update.update(state="downloading", progress=0.0, error="")
        th = threading.Thread(target=_download, args=(url, path), daemon=True)
        _dl["thread"] = th
        th.start()
        _timer_add(_install_step, first_interval=0.1)
        try:
            from . import panel as P
            P.start_anim()
        except Exception:
            pass
        return {'FINISHED'}


# ------------------------------------------------------------------ shortcuts
MODAL_KEYS = [
    ("Draw Shape", "P R C N E S D G A L H F T shape · O curve/solid · X cut · M mirror · Ctrl grid · "
                   "Shift 15° · numbers + Enter = exact size · Backspace undo"),
    ("Edge Cutter", "drag = width · wheel = segments · C round/chamfer · Tab what to cut · Shift fine"),
    ("Modal Seam", "S seam · H sharp · C crease · B bevel weight · 1–4 / Tab mode · Shift+click clear"),
    ("Bend Face", "drag = angle · Ctrl 15° steps · Shift fine"),
    ("Resample", "wheel or + / − = segments · Enter apply · Esc cancel"),
    ("Quick Loops", "wheel = number of loops · drag = spread · click apply"),
    ("Slide Merge", "drag a vertex onto another · release merges"),
    ("Attach", "click places · wheel turns · Shift+click keeps placing copies · Esc cancel"),
    ("Multi-Cut", "click edges · Ctrl+click edge loop · Shift steps"),
    ("Balloons", "H hide/show · drag title to move · double-click title to dock"),
    ("Panel", "keys 1–8 run your favorites (where: Preferences › General › Favorite keys) · "
              "Ctrl+Shift+Space search · Ctrl+Shift+Alt+Space show/hide"),
]


_KEYMAP_HIDDEN = {"modpro.sheet_hud_click"}      # pass-through click helpers: nothing to rebind


def _keymap_modules():
    """Every Mako key item, for Preferences > Shortcuts (rebind / turn off)."""
    import importlib
    out = []
    for name in ("marking", "interactive", "smooth", "hud", "pie", "panel", "palette", "shortcuts_overlay",
                 "sheet_ops", "quaddraw", "softsel", "keymap_maya"):
        try:
            m = importlib.import_module(f"{__package__}.{name}")
        except Exception:
            continue
        for attr in ("addon_keymaps", "_keymaps", "_kmis"):
            items = getattr(m, attr, None)
            if items:
                for km, kmi in list(items):
                    try:
                        if kmi.idname in _KEYMAP_HIDDEN:
                            continue
                    except ReferenceError:
                        continue
                    out.append((km, kmi))
                break
    return out


def _user_kmi(kc, km_addon, kmi_addon):
    km = kc.keymaps.get(km_addon.name)
    if km is None:
        return None, None
    for kmi in km.keymap_items:
        if kmi.idname != kmi_addon.idname:
            continue
        ok = True
        pa, pu = kmi_addon.properties, kmi.properties
        if pa is not None and pu is not None:
            for prop in pa.bl_rna.properties:
                k = prop.identifier
                if k == "rna_type":
                    continue
                try:
                    if getattr(pu, k) != getattr(pa, k):
                        ok = False
                        break
                except (AttributeError, TypeError):
                    pass
        if ok:
            return km, kmi
    return km, None


def draw_shortcuts(layout, context):
    import rna_keymap_ui
    kc = context.window_manager.keyconfigs.user
    col = layout.column()
    col.label(text="Change any Mako key here (click the key, press the new one). The X turns it off.",
              icon='INFO')
    shown = set()
    box = col.box()
    for km_a, kmi_a in _keymap_modules():
        try:
            key = (km_a.name, kmi_a.idname, kmi_a.type, kmi_a.ctrl, kmi_a.shift, kmi_a.alt)
        except ReferenceError:
            continue
        if key in shown:
            continue
        shown.add(key)
        if kc is None:
            box.label(text=f"{kmi_a.name or kmi_a.idname}: {kmi_a.to_string()}")
            continue
        try:
            km, kmi = _user_kmi(kc, km_a, kmi_a)
            if kmi is not None:
                box.context_pointer_set("keymap", km)
                rna_keymap_ui.draw_kmi([], kc, km, kmi, box, 0)
        except Exception as ex:
            log_error("shortcuts", ex)
    col.separator()
    col.label(text="Keys inside the tools", icon='MOUSE_LMB_DRAG')
    box = col.box()
    for tool, keys in MODAL_KEYS:
        row = box.row()
        split = row.split(factor=0.22)
        split.label(text=tool)
        split.label(text=keys)


def all_shortcuts():
    """[(name, keys)] for tests and the panel."""
    out = []
    for km_a, kmi_a in _keymap_modules():
        try:
            out.append((kmi_a.name or kmi_a.idname, kmi_a.to_string()))
        except ReferenceError:
            pass
    return out


class MODPRO_OT_shortcuts(bpy.types.Operator):
    """See and change every Mako shortcut"""
    bl_idname = "modpro.shortcuts"
    bl_label = "Shortcuts"

    def execute(self, context):
        from .marking import get_prefs
        p = get_prefs(context)
        if p is not None:
            p.prefs_tab = 'KEYS'
        try:
            bpy.ops.screen.userpref_show(section='EXTENSIONS' if hasattr(context.preferences, "extensions") else 'ADDONS')
            context.window_manager.extension_search = "Mako"
        except Exception:
            try:
                context.window_manager.addon_search = "Mako"
            except Exception:
                pass
        try:
            bpy.ops.preferences.addon_expand(module=__package__)
        except Exception:
            pass
        return {'FINISHED'}


def draw_support(layout, prefs, context):
    col = layout.column()
    box = col.box()
    box.label(text="Updates", icon='FILE_REFRESH')
    box.prop(prefs, "check_updates")
    box.prop(prefs, "update_url")
    box.operator("modpro.check_update", icon='FILE_REFRESH')
    st = update["state"]
    msg = {"idle": "Not checked yet", "off": "Off (no address, or online access is off)",
           "checking": "Checking…", "latest": f"You have the latest ({version_str()})",
           "available": f"Mako {update['version']} is available", "installed": "Installed · up to date",
           "error": "Could not check: " + update.get("error", "")}.get(st, st)
    # its own line under the button (beside it, half a row cut the message off at larger UI scales)
    icon = {"latest": 'CHECKMARK', "available": 'IMPORT', "error": 'ERROR', "checking": 'SORTTIME'}.get(st, 'INFO')
    box.label(text=msg, icon=icon)
    if st == "available":
        box.operator("modpro.update_install", text=f"Update to {update['version']}", icon='IMPORT')
    if not online_ok():
        box.label(text="Blender's online access is off (Preferences → System → Network)", icon='ERROR')
    box = col.box()
    box.label(text="Help", icon='HELP')
    box.prop(prefs, "support_email")
    box.operator("modpro.bug_report", icon='URL')


classes = (MODPRO_OT_bug_report, MODPRO_OT_check_update, MODPRO_OT_update_install, MODPRO_OT_shortcuts)


def register():
    reset_progress()            # a just-loaded module is never mid-update: drop any indicator left by the
    for c in classes:           # module that ran before an in-session update reloaded Mako
        bpy.utils.register_class(c)
    _timer_add(_startup_check, first_interval=4.0)
    _timer_add(_settings_start, first_interval=0.5)


def unregister():
    _timers_clear()
    try:
        save_settings(force=True)
    except Exception:
        pass
    for t in (_settings_tick, _settings_start):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
    if bpy.app.timers.is_registered(_startup_check):
        bpy.app.timers.unregister(_startup_check)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
