# Mako Mesh — Send Feedback dialog (bug, idea, question or praise)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Send feedback: a small dialog for a bug, an idea, something confusing or praise.

Privacy first, and no server of ours:
- nothing is ever sent by Mako itself; every way out is a button the person clicks;
- "Open GitHub issue" opens a pre-filled issue page in the browser (the person reviews and submits it there);
- "Copy" puts the text on the clipboard; "Email" opens the mail app with a pre-filled message (only when the
  owner has set FEEDBACK_EMAIL, or a support e-mail is set in the preferences);
- the system info is optional, and the dialog shows exactly the lines that would be included;
- the screenshot is saved on this computer only: the person attaches it by hand if they want to.
"""
import os
import time
import platform
import tempfile
import urllib.parse
import bpy
from bpy.props import StringProperty, BoolProperty, EnumProperty, PointerProperty

# Address that receives feedback by e-mail. When empty, the "Email" button is hidden (the GitHub and Copy buttons
# always work).
FEEDBACK_EMAIL = "kayquedeleonai@gmail.com"

GITHUB_NEW_ISSUE = "https://github.com/kayquedeleonai-droid/makomesh-blender/issues/new"
MAX_URL = 7000          # browsers and GitHub accept more, but long URLs get cut by some proxies / mail apps
MAX_MAILTO = 1800       # mail apps on Windows cut mailto: links near 2k characters
MAX_MESSAGE = 2000      # what the text field keeps

KINDS = (
    ('BUG', "Bug", "Something broke or gave a wrong result", 'ERROR', 0),
    ('IDEA', "Idea", "A tool or option you would like", 'LIGHT', 1),
    ('CONFUSING', "Something confusing", "A label, a key or a result that didn't make sense", 'QUESTION', 2),
    ('PRAISE', "Praise", "Something that worked well", 'FUND', 3),
)
KIND_LABEL = {k[0]: k[1] for k in KINDS}
KIND_TAG = {'BUG': "Bug", 'IDEA': "Idea", 'CONFUSING': "Confusing", 'PRAISE': "Praise"}


# ------------------------------------------------------------------ what gets sent
def mako_version():
    try:
        from . import support
        return support.version_str() or "unknown"
    except Exception:
        return "unknown"


def active_tool(context):
    """The tool in the toolbar for the current mode, plus the last tool run from the Mako palette (if any)."""
    name = ""
    try:
        t = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        name = t.idname if t is not None else ""
    except Exception:
        name = ""
    last = ""
    try:
        from . import palette
        r = palette.recent_keys()
        last = r[0].split("|")[0] if r else ""
    except Exception:
        last = ""
    return name or "(none)", last or "(none)"


def system_lines(context):
    """Exactly the lines added when 'Attach system info' is on. No file paths, names, user or scene data."""
    bh = getattr(bpy.app, "build_hash", b"")
    bh = bh.decode() if isinstance(bh, bytes) else str(bh)
    tool, last = active_tool(context)
    return [
        f"Mako Mesh: {mako_version()}",
        f"Blender: {bpy.app.version_string} ({bh[:12]})",
        f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Mode: {context.mode}",
        f"Active tool: {tool}",
        f"Last Mako tool: {last}",
    ]


def clean(text, limit=MAX_MESSAGE):
    return (text or "").replace("\r", "").strip()[:limit]


def issue_title(kind, message):
    msg = " ".join(clean(message).split())
    short = msg[:70] + ("…" if len(msg) > 70 else "")
    return f"[{KIND_TAG.get(kind, 'Feedback')}] {short or KIND_LABEL.get(kind, 'Feedback')}"


def report_body(kind, message, email="", info=None, screenshot="", note=""):
    """The text of the report (Markdown, readable as plain text too)."""
    out = [f"**Type:** {KIND_LABEL.get(kind, kind)}", "", "**Message:**", "", clean(message) or "(empty)"]
    if note:
        out += ["", note]
    if email.strip():
        out += ["", f"**Reply to:** {email.strip()}"]
    if screenshot:
        out += ["", "**Screenshot:** saved on my computer — I'll drag it into this issue / attach it to the e-mail."]
    if info:
        out += ["", "**System info:**", "", "```"] + list(info) + ["```"]
    out += ["", "_Sent from the Mako Mesh feedback dialog._"]
    return "\n".join(out)


def q(s):
    return urllib.parse.quote(s, safe="")


def github_url(kind, message, email="", info=None, screenshot="", limit=MAX_URL):
    """(url, cut) — a pre-filled 'new issue' URL no longer than `limit`. When the message has to be shortened,
    cut is True and the body says so (the full text is put on the clipboard by the operator)."""
    title = issue_title(kind, message)

    def build(msg, note=""):
        body = report_body(kind, msg, email, info, screenshot, note)
        return f"{GITHUB_NEW_ISSUE}?title={q(title)}&body={q(body)}"

    msg = clean(message)
    url = build(msg)
    if len(url) <= limit:
        return url, False
    note = "_(message shortened — the full text is on my clipboard, pasted below if needed)_"
    lo, hi = 0, len(msg)
    while lo < hi:                                  # the longest prefix that fits
        mid = (lo + hi + 1) // 2
        if len(build(msg[:mid] + "…", note)) <= limit:
            lo = mid
        else:
            hi = mid - 1
    url = build(msg[:lo] + "…", note)
    if len(url) > limit:                            # info alone too long (never in practice): drop it
        url = build(msg[:lo] + "…", note).split("&body=")[0] + "&body=" + q(note)
    return url, True


def feedback_email(context=None):
    """FEEDBACK_EMAIL, or the support e-mail set in Mako's preferences. Empty = no Email button."""
    e = (FEEDBACK_EMAIL or "").strip()
    if e:
        return e
    try:
        from .marking import get_prefs
        p = get_prefs(context or bpy.context)
        return (getattr(p, "support_email", "") or "").strip()
    except Exception:
        return ""


def mailto_url(to, kind, message, email="", info=None, screenshot="", limit=MAX_MAILTO):
    subject = f"Mako Mesh {mako_version()} · " + issue_title(kind, message)
    body = report_body(kind, message, email, info, screenshot)
    url = f"mailto:{to}?subject={q(subject)}&body={q(body)}"
    if len(url) <= limit:
        return url, False
    short = "The full report is on my clipboard — pasted below:\n\n"
    return f"mailto:{to}?subject={q(subject)}&body={q(short)}", True


def _open_url(url):
    """The one way out: the browser / mail app opens, the person decides. (Tests replace this.)"""
    bpy.ops.wm.url_open(url=url)


def _copy(context, text):
    try:
        context.window_manager.clipboard = text
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ form state (one per window manager)
class MODPRO_PG_feedback(bpy.types.PropertyGroup):
    kind: EnumProperty(name="Type", items=KINDS, default='BUG')
    message: StringProperty(name="Message", description="What happened, or what you would like (one or two lines)",
                            default="", maxlen=MAX_MESSAGE)
    email: StringProperty(name="Email (optional)", description="Only if you want an answer. It goes in the text "
                          "you send, nowhere else", default="", maxlen=200)
    attach_info: BoolProperty(name="Attach system info", default=True,
                              description="Add the lines shown below (versions, OS, mode, tool). Nothing else")
    screenshot: StringProperty(name="Screenshot", default="", subtype='FILE_PATH',
                               description="Saved on this computer only. Attach it yourself if you want")


def form(context):
    return context.window_manager.modpro_feedback


def _info(context, f):
    return system_lines(context) if f.attach_info else None


def _shot(f):
    return f.screenshot if f.screenshot and os.path.exists(f.screenshot) else ""


# ------------------------------------------------------------------ operators
class MODPRO_OT_feedback(bpy.types.Operator):
    """Send a bug, an idea or praise to the Mako team. You see everything before it leaves: it opens in your
browser or mail app, or goes to the clipboard. Nothing is sent automatically"""
    bl_idname = "modpro.feedback"
    bl_label = "Send Feedback"
    bl_options = {'REGISTER'}

    def invoke(self, context, event):
        wm = context.window_manager
        try:
            return wm.invoke_props_dialog(self, width=480, title="Send feedback to Mako",
                                          confirm_text="Send by e-mail" if feedback_email(context)
                                          else "Open GitHub issue")
        except TypeError:                                   # Blender before 4.1 (not supported, but be kind)
            return wm.invoke_props_dialog(self, width=480)

    def draw(self, context):
        f = form(context)
        lay = self.layout
        lay.use_property_split = False
        lay.row().prop(f, "kind", expand=True)
        try:
            lay.prop(f, "message", text="", placeholder="What happened? What did you expect?")
        except TypeError:                                   # no placeholder argument in this Blender
            lay.prop(f, "message", text="")
        lay.prop(f, "email", icon='USER')
        lay.prop(f, "attach_info")
        if f.attach_info:
            box = lay.box().column(align=True)
            box.scale_y = 0.8
            for ln in system_lines(context):
                box.label(text=ln)
        row = lay.row(align=True)
        row.operator("modpro.feedback_screenshot", icon='RESTRICT_RENDER_OFF',
                     text="Retake screenshot" if _shot(f) else "Save a screenshot of the 3D view")
        if _shot(f):
            row.operator("modpro.feedback_show_shot", text="", icon='FILE_FOLDER')
            lay.label(text="Saved only on this computer — drag it into the issue / e-mail yourself.", icon='INFO')
        lay.separator()
        row = lay.row(align=True)
        row.operator("modpro.feedback_send", text="Copy to clipboard", icon='COPYDOWN').target = 'CLIPBOARD'
        if feedback_email(context):
            row.operator("modpro.feedback_send", text="Email", icon='URL').target = 'EMAIL'
        lay.label(text="Nothing is sent until you submit it in your browser or mail app.", icon='LOCKED')

    def execute(self, context):
        # support goes by e-mail when the address is set (FEEDBACK_EMAIL / Preferences > support e-mail)
        return bpy.ops.modpro.feedback_send(target='EMAIL' if feedback_email(context) else 'GITHUB')


class MODPRO_OT_feedback_send(bpy.types.Operator):
    """Open the pre-filled feedback (GitHub issue or e-mail) or copy it. Nothing is sent automatically"""
    bl_idname = "modpro.feedback_send"
    bl_label = "Send Feedback (open / copy)"
    bl_options = {'INTERNAL'}

    target: EnumProperty(items=(('GITHUB', "GitHub issue", ""), ('EMAIL', "Email", ""),
                                ('CLIPBOARD', "Clipboard", "")), default='GITHUB', options={'SKIP_SAVE'})

    def execute(self, context):
        f = form(context)
        if not clean(f.message) and f.kind != 'PRAISE':
            self.report({'WARNING'}, "Write a line about it first")
            return {'CANCELLED'}
        info, shot = _info(context, f), _shot(f)
        full = issue_title(f.kind, f.message) + "\n\n" + report_body(f.kind, f.message, f.email, info, shot)
        if self.target == 'CLIPBOARD':
            ok = _copy(context, full)
            self.report({'INFO'} if ok else {'WARNING'},
                        "Feedback copied — paste it anywhere (Discord, Superhive message, e-mail)" if ok
                        else "Couldn't reach the clipboard")
            return {'FINISHED'} if ok else {'CANCELLED'}
        if self.target == 'EMAIL':
            to = feedback_email(context)
            if not to:
                self.report({'WARNING'}, "No feedback e-mail set: use GitHub or Copy")
                return {'CANCELLED'}
            url, cut = mailto_url(to, f.kind, f.message, f.email, info, shot)
            _copy(context, full)
            _open_url(url)
            self.report({'INFO'}, "Mail app opened" + (" · the full text is on the clipboard: paste it" if cut else ""))
            return {'FINISHED'}
        url, cut = github_url(f.kind, f.message, f.email, info, shot)
        if cut:
            _copy(context, full)
        _open_url(url)
        self.report({'INFO'}, "GitHub opened in your browser: check the text and press Submit"
                    + (" · message shortened, the full text is on the clipboard" if cut else ""))
        return {'FINISHED'}


def screenshot_dir():
    d = os.path.join(tempfile.gettempdir(), "Mako feedback")
    os.makedirs(d, exist_ok=True)
    return d


class MODPRO_OT_feedback_screenshot(bpy.types.Operator):
    """Save a picture of the 3D view on this computer (it is not uploaded: attach it yourself if you want)"""
    bl_idname = "modpro.feedback_screenshot"
    bl_label = "Feedback Screenshot"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        win = context.window
        area = context.area if (context.area and context.area.type == 'VIEW_3D') else None
        if area is None and win is not None:
            area = next((a for a in win.screen.areas if a.type == 'VIEW_3D'), None)
        if win is None or area is None or bpy.app.background:
            self.report({'WARNING'}, "No 3D view to capture")
            return {'CANCELLED'}
        path = os.path.join(screenshot_dir(), time.strftime("Mako-feedback-%Y%m%d-%H%M%S.png"))
        try:
            with context.temp_override(window=win, area=area):
                bpy.ops.screen.screenshot_area(filepath=path)
        except Exception as e:
            self.report({'WARNING'}, f"Screenshot failed: {e}")
            return {'CANCELLED'}
        form(context).screenshot = path
        self.report({'INFO'}, "Screenshot saved: " + path)
        return {'FINISHED'}


class MODPRO_OT_feedback_show_shot(bpy.types.Operator):
    """Open the folder with the screenshot, so you can drag it into the issue or e-mail"""
    bl_idname = "modpro.feedback_show_shot"
    bl_label = "Show Screenshot"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        p = form(context).screenshot
        if not p or not os.path.exists(p):
            return {'CANCELLED'}
        bpy.ops.wm.path_open(filepath=os.path.dirname(p))
        return {'FINISHED'}


def _help_menu(self, context):
    self.layout.separator()
    self.layout.operator("modpro.feedback", text="Mako Mesh: Send Feedback…", icon='HELP')


classes = (MODPRO_PG_feedback, MODPRO_OT_feedback, MODPRO_OT_feedback_send, MODPRO_OT_feedback_screenshot,
           MODPRO_OT_feedback_show_shot)

_HELPERS = ("modpro.feedback_send", "modpro.feedback_screenshot", "modpro.feedback_show_shot")
_PALETTE_WORDS = "feedback bug report idea suggestion confusing praise contact support issue github email"


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.modpro_feedback = PointerProperty(type=MODPRO_PG_feedback)
    try:
        bpy.types.TOPBAR_MT_help.append(_help_menu)          # Blender's Help menu: "Mako Mesh: Send Feedback…"
    except Exception:
        pass
    try:                                                     # command palette: words + group (no palette logic touched)
        from . import palette, library
        palette.KEYWORDS.setdefault("feedback", _PALETTE_WORDS)
        palette.MODULE_GROUP.setdefault("feedback", "Mako")
        palette.HIDDEN.update(_HELPERS)                       # the dialog's own buttons aren't tools
        library._REG = []                                     # rebuilt on next search, now with Send Feedback
        palette._ENTRIES["list"] = []
    except Exception:
        pass


def unregister():
    try:
        bpy.types.TOPBAR_MT_help.remove(_help_menu)
    except Exception:
        pass
    try:
        del bpy.types.WindowManager.modpro_feedback
    except Exception:
        pass
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
