"""Shared parsing of the manual's Markdown source (used by build_manual.py and manual_sync.py).

Custom syntax (all on their own lines):
  :::tool modpro.op_id [prop=VALUE ...] [key="Ctrl+B"] [title="Name"] [where="Cuts tab"]
  ...markdown...
  :::
  :::tools section=retopo [mode=edit] [groups="A,B"] [skip="modpro.x,modpro.y"]
  :::tools
  modpro.add kind=BOLT
  :::
  :::tip / :::note / :::warn [title="..."]  ...  :::
  :::planned id=smart_menu title="Smart Menu"  ...  :::      (a section to fill when the feature merges)
  :::sprite modpro_bevel caption="..."   (one line)
  :::generated changelog|prefs|keymap|anatomy|tabs   (one line)
Inline:
  [[Ctrl+B]]         keyboard chips
  {op=modpro.palette key="Alt+Space"}   sync marker at the end of a table row or line (not rendered)
"""
import re, shlex

BLOCK_RE = re.compile(r"^:::(\w+)\s*(.*)$")
OPMARK_RE = re.compile(r"\{op=([\w.]+)(?:\s+key=\"([^\"]*)\")?\}")
KBD_RE = re.compile(r"\[\[([^\]]+)\]\]")


def parse_attrs(s):
    """'modpro.add kind=BOLT key="Ctrl+B"' -> (['modpro.add'], {'kind': 'BOLT', 'key': 'Ctrl+B'})"""
    pos, kw = [], {}
    try:
        parts = shlex.split(s)
    except ValueError:
        parts = s.split()
    for p in parts:
        if "=" in p and not p.startswith("modpro."):
            k, v = p.split("=", 1)
            kw[k] = v
        else:
            pos.append(p)
    return pos, kw


def split_front(text):
    meta = {}
    if text.startswith("---\n"):
        end = text.index("\n---", 4)
        for ln in text[4:end].splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                meta[k.strip()] = v.strip()
        text = text[end + 4:].lstrip("\n")
    return meta, text


def blocks(text):
    """Yields ('text', str) and ('block', kind, args_str, body_lines) items. Blocks don't nest (except a body may
    contain plain markdown). One-line kinds: sprite, generated, and tools with section=."""
    lines = text.splitlines()
    i, buf = 0, []
    while i < len(lines):
        m = BLOCK_RE.match(lines[i])
        if m and m.group(1) not in ("",):
            kind, args = m.group(1), m.group(2)
            if buf:
                yield ("text", "\n".join(buf)); buf = []
            if kind in ("sprite", "generated") or (kind == "tools" and "section=" in args):
                yield ("block", kind, args, [])
                i += 1
                continue
            body = []
            i += 1
            while i < len(lines) and lines[i].strip() != ":::":
                body.append(lines[i])
                i += 1
            i += 1
            yield ("block", kind, args, body)
            continue
        buf.append(lines[i])
        i += 1
    if buf:
        yield ("text", "\n".join(buf))


def parse_key(s):
    """'Ctrl+Shift+Space' -> frozenset({'CTRL','SHIFT'}), 'SPACE'"""
    alias = {"SPACE": "SPACE", "ESC": "ESC", "'": "QUOTE", "QUOTE": "QUOTE", "?": "SLASH+SHIFT", "/": "SLASH",
             "PGUP": "PAGE_UP", "PGDN": "PAGE_DOWN", "PAGE UP": "PAGE_UP", "PAGE DOWN": "PAGE_DOWN", "PAGE UP": "PAGE_UP", "PAGE DOWN": "PAGE_DOWN", "1": "ONE",
             "2": "TWO", "3": "THREE", "4": "FOUR", "5": "FIVE", "6": "SIX", "7": "SEVEN", "8": "EIGHT", "RMB": "RIGHTMOUSE",
             "LMB": "LEFTMOUSE", "MMB": "MIDDLEMOUSE", "ENTER": "RET", "DEL": "DEL", "TAB": "TAB", "F1": "F1"}
    parts = [p.strip() for p in re.split(r"\+(?=.)", s.strip())]
    mods = set()
    key = None
    for p in parts:
        u = p.upper()
        if u in ("CTRL", "SHIFT", "ALT", "CMD", "OS"):
            mods.add({"CMD": "OSKEY", "OS": "OSKEY"}.get(u, u))
        else:
            k = alias.get(u, u)
            if "+SHIFT" in k:
                k = k.split("+")[0]
                mods.add("SHIFT")
            key = k
    return frozenset(mods), key


def kmi_key(k):
    mods = set()
    for m in ("ctrl", "shift", "alt", "oskey"):
        if k.get(m):
            mods.add(m.upper())
    return frozenset(mods), k["type"]
