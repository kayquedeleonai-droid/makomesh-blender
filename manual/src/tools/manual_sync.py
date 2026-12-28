"""Keeps the Mako Mesh manual in sync with the add-on.

    python3 manual/src/tools/manual_sync.py [--addon <repo>/modpro] [--changelog <repo>/CHANGELOG.md] [--no-snapshot] [--out report.md]

The release gate is the add-on QA test tests/test_manual_sync.py (it also checks removed tools, families and the
panel's controls); this script is the detailed, card-by-card report.

What it checks (errors make the exit code 1):
  1. Tools missing from the manual: every NEW_TOOLS entry needs a ":::tool <op>" card; every tile the panel shows
     must appear in a card, a ":::tools" list or a ":::tools section=..." grid.
  2. Tools the manual mentions that no longer exist: operator ids in cards / lists / {op=...} markers that the
     add-on doesn't register, sections that don't exist, and names of tools removed since the last snapshot.
  3. Shortcuts: every {op=... key="..."} marker and every card key="..." must match a key the add-on registers
     for that operator; every operator with a registered key must be documented by at least one marker.
  4. CHANGELOG: the newest heading must be the manifest version, and the built changelog page must contain it.
  5. Old names (ModPro, "Mako Mod"), competitor brand names and banned words in the manual's prose.
  6. Missing images, broken internal links and anchors in the built site.
Reported but not errors: "Coming soon" sections waiting for a feature (:::planned), and cards that override an
outdated code tooltip (desc="...") together with the tooltip the code has now.

With Blender's Python module available, the add-on is read from Blender itself (tools/addon_snapshot.py refreshes
manual/src/_data/addon.json). Without it, a static scan of the source is used (operators, NEW_TOOLS, keymap calls)."""
import os, re, sys, ast, json, argparse, subprocess, shutil, glob, html
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mdext

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # <repo>/manual/src
ROOT = os.path.dirname(os.path.dirname(SRC))                              # <repo>
DATA = os.path.join(SRC, "_data", "addon.json")
PREV = os.path.join(SRC, "_data", "addon.prev.json")
ap = argparse.ArgumentParser()
ap.add_argument("--addon", default=os.environ.get("MAKO_ADDON", os.path.join(ROOT, "modpro")))
ap.add_argument("--changelog", default=os.environ.get("MAKO_CHANGELOG", ""))
ap.add_argument("--no-snapshot", action="store_true", help="don't run Blender; use the existing snapshot or a static scan")
ap.add_argument("--out", default="")
a = ap.parse_args()
ADDON = os.path.abspath(a.addon)
CHANGELOG = a.changelog or os.path.join(ROOT, "CHANGELOG.md")

errors, warns, infos = [], [], []
def err(cat, msg): errors.append((cat, msg))
def warn(cat, msg): warns.append((cat, msg))
def info(cat, msg): infos.append((cat, msg))

# ------------------------------------------------------------------ 0. the add-on
mode = "static"
snap = None
if not a.no_snapshot:
    try:
        import importlib.util
        if importlib.util.find_spec("bpy") is not None:
            if os.path.exists(DATA):
                shutil.copy(DATA, PREV)
            r = subprocess.run([sys.executable, os.path.join(SRC, "tools", "addon_snapshot.py"), "--addon", ADDON,
                                "--out", DATA], capture_output=True, text=True, timeout=900)
            if r.returncode == 0 and os.path.exists(DATA):
                mode = "blender"
            else:
                warn("setup", "addon_snapshot.py failed; falling back to the static scan:\n" + r.stdout[-800:] + r.stderr[-800:])
    except Exception as e:
        warn("setup", f"could not run Blender: {e}")
if mode == "blender" or (a.no_snapshot and os.path.exists(DATA)):
    snap = json.load(open(DATA))
    mode = mode if mode == "blender" else "snapshot"


def static_scan():
    """operators (bl_idname -> bl_label), NEW_TOOLS, keymap calls — from the source, without Blender."""
    ops, nt, kms = {}, [], []
    cls_id = {}
    for f in glob.glob(os.path.join(ADDON, "*.py")):
        src = open(f, encoding="utf-8").read()
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            warn("static", f"{os.path.basename(f)}: {e}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                d = {}
                for st in node.body:
                    if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                        try:
                            d[st.targets[0].id] = ast.literal_eval(st.value)
                        except Exception:
                            pass
                idn = d.get("bl_idname")
                if isinstance(idn, str) and idn.startswith("modpro."):
                    ops[idn] = {"label": d.get("bl_label", idn), "desc": ast.get_docstring(node) or d.get("bl_description", "")}
                    cls_id[node.name] = idn
        if os.path.basename(f) == "newtools.py":
            for node in ast.walk(tree):
                if isinstance(node, (ast.Assign, ast.AugAssign)) and isinstance(node.value, ast.List):
                    try:
                        nt += [list(e) for e in ast.literal_eval(node.value)]
                    except Exception:
                        pass
        for m in re.finditer(r"keymap_items\.new\(\s*([\w.\"']+)\s*,\s*'(\w+)'\s*,\s*'PRESS'([^)]*)\)", src):
            opx, key, rest = m.groups()
            kms.append({"idname": opx.strip("'\""), "type": key, "ctrl": "ctrl=True" in rest, "shift": "shift=True" in rest,
                        "alt": "alt=True" in rest, "oskey": False, "props": {}, "keymap": "?", "src": os.path.basename(f)})
    for k in kms:
        if k["idname"].endswith(".bl_idname"):
            k["idname"] = cls_id.get(k["idname"].split(".")[0], k["idname"])
    return {"operators": ops, "new_tools": nt, "keymaps": kms, "tiles_object": {}, "tiles_edit": {}, "manifest": {}}


if snap is None:
    snap = static_scan()
    try:
        import tomllib
        snap["manifest"] = tomllib.load(open(os.path.join(ADDON, "blender_manifest.toml"), "rb"))
    except Exception:
        pass
    info("setup", "static scan: panel tiles can't be checked without Blender (keys registered in loops are not seen)")

OPS = snap["operators"]
KMS = [k for k in snap["keymaps"] if k["idname"].startswith("modpro.") or k["idname"] == "wm.call_menu_pie"]
TILES = []                       # the A2 panel's tiles when the snapshot has them (what people see)
for m in ("object", "edit"):
    if snap.get("panel"):
        for sec, r in snap["panel"].items():
            for _fam, ts in r.get(m, []):
                TILES += [(m, sec, t) for t in ts]
        continue
    for sec, r in snap.get(f"tiles_{m}", {}).items():
        for g in r.get("groups", []):
            for t in g["tiles"]:
                TILES.append((m, sec, t))
SECTIONS = set(snap.get("tiles_object", {}).keys())

# ------------------------------------------------------------------ 1. the manual's source
pages = {}
for f in sorted(glob.glob(os.path.join(SRC, "pages", "*.md"))):
    meta, text = mdext.split_front(open(f, encoding="utf-8").read())
    pages[os.path.basename(f)] = (meta, text)

cards = []          # (page, op, props, kw)
listed = []         # (page, op, props)
grids = []          # (page, section, mode, groups, skip)
markers = []        # (page, op, key)
planned = []        # (page, id, title)
prose = {}          # page -> text outside code
for pg, (meta, text) in pages.items():
    plain = []
    for it in mdext.blocks(text):
        if it[0] == "text":
            plain.append(it[1])
            continue
        _b, kind, args_s, body = it
        pos, kw = mdext.parse_attrs(args_s)
        if kind == "tool":
            props = {k: v for k, v in kw.items() if k not in ("key", "title", "where", "id", "cat", "desc", "keyop")}
            cards.append((pg, pos[0], props, kw))
            plain.append("\n".join(body))
        elif kind == "tools":
            if "section" in kw:
                grids.append((pg, kw["section"], kw.get("mode", "object"),
                              {g.strip() for g in kw.get("groups", "").split(",") if g.strip()},
                              set(kw.get("skip", "").split(","))))
            for ln in body:
                if ln.strip():
                    p2, k2 = mdext.parse_attrs(ln.strip())
                    listed.append((pg, p2[0], k2))
        elif kind == "planned":
            planned.append((pg, kw.get("id", "?"), kw.get("title", "")))
            plain.append("\n".join(body))
        elif kind in ("tip", "note", "warn"):
            plain.append("\n".join(body))
    txt = "\n".join(plain)
    for m in mdext.OPMARK_RE.finditer(txt):
        markers.append((pg, m.group(1), m.group(2)))
    prose[pg] = txt


def norm_props(p):
    return {k: str(v) for k, v in p.items()}


def covered(op, props, sec, mode, group_title):
    for _pg, o, p, _kw in cards:
        if o == op and all(props.get(k) == v for k, v in p.items()):
            return True
    for _pg, o, p in listed:
        if o == op and all(props.get(k) == v for k, v in norm_props(p).items()):
            return True
    head = re.sub(r"\s*\(.*\)$", "", group_title or "")
    for _pg, s, m, groups, skip in grids:
        if s == sec and op not in skip and (not groups or head in groups or sec == "criar"):
            if m == mode or any(t[0] == m and t[1] == s and t[2]["idname"] == op for t in TILES):
                return True
    for _pg, o, _k in markers:
        if o == op and not props:
            return True
    return False


# ------------------------------------------------------------------ 2. checks
# 2.1 NEW_TOOLS need a card
card_ops = {c[1] for c in cards}
for e in snap.get("new_tools", []):
    sec, label, op = e[0], e[1], e[2]
    if op not in card_ops:
        err("missing", f"NEW_TOOLS '{label}' ({op}, section {sec}) has no ':::tool {op}' card")

# 2.2 every panel tile documented
if TILES:
    group_of = {}
    for m in ("object", "edit"):
        for sec, r in (snap.get("panel") or {}).items():
            for fam, ts in r.get(m, []):
                for t in ts:
                    group_of[(m, sec, t["idname"], json.dumps(t["props"], sort_keys=True))] = fam
    seen = set()
    for m, sec, t in TILES:
        k = (sec, t["idname"], json.dumps(t["props"], sort_keys=True))
        if k in seen:
            continue
        seen.add(k)
        if not covered(t["idname"], t["props"], sec, m, group_of.get((m,) + k, "")):
            err("missing", f"tile '{t['text']}' ({t['idname']} {t['props'] or ''}) in section '{sec}' ({m} mode) is not in the manual")

# 2.3 references to things that don't exist
for pg, op, props, kw in cards:
    if op not in OPS:
        err("gone", f"{pg}: card ':::tool {op}' — the add-on has no such operator")
for pg, op, props in listed:
    if op not in OPS:
        err("gone", f"{pg}: tools list mentions {op} — the add-on has no such operator")
for pg, op, key in markers:
    if op not in OPS and op != "wm.call_menu_pie":
        err("gone", f"{pg}: marker {{op={op}}} — the add-on has no such operator")
for pg, sec, m, groups, skip in grids:
    if SECTIONS and sec not in SECTIONS:
        err("gone", f"{pg}: ':::tools section={sec}' — no such panel section")
    elif groups and snap.get(f"tiles_{m}"):
        have = ({f for f, _ts in snap["panel"].get(sec, {}).get(m, [])} if snap.get("panel", {}).get(sec) else
                {re.sub(r"\s*\(.*\)$", "", g["title"] or "") for g in snap[f"tiles_{m}"].get(sec, {}).get("groups", [])})
        for g in groups - have:
            err("gone", f"{pg}: ':::tools section={sec} groups=…' names group '{g}', which the section no longer has")
if os.path.exists(PREV) and TILES:
    prev = json.load(open(PREV))
    old = {v["label"] for v in prev["operators"].values()} | {t["text"] for s in prev.get("tiles_object", {}).values()
                                                            for g in s.get("groups", []) for t in g["tiles"]}
    now = {v["label"] for v in OPS.values()} | {t[2]["text"] for t in TILES} | {t[2].get("orig", "") for t in TILES} | \
          {t["text"] for s in snap.get("tiles_object", {}).values() for g in s.get("groups", []) for t in g["tiles"]} | \
          {t["text"] for s in snap.get("tiles_edit", {}).values() for g in s.get("groups", []) for t in g["tiles"]}
    for name in sorted(old - now):
        if len(name) < 4:
            continue
        for pg, txt in prose.items():
            if re.search(r"\*\*" + re.escape(name) + r"\*\*", txt):
                err("gone", f"{pg}: mentions **{name}**, a tool that no longer exists (it was in the previous snapshot)")

# 2.4 shortcuts
keyerr = err if mode != "static" else warn       # the static scan can't see keys registered in loops


def kmi_keys(op):
    return {mdext.kmi_key(k) for k in KMS if k["idname"] == op}

for pg, op, key in markers:
    if not key:
        continue
    want = mdext.parse_key(key)
    have = kmi_keys(op)
    if not have:
        keyerr("keys", f"{pg}: {op} documented with [{key}] but the add-on registers no key for it")
    elif want not in have:
        hs = ", ".join("+".join(sorted(m) + [t]) for m, t in have)
        keyerr("keys", f"{pg}: {op} documented with [{key}] but the add-on's key is {hs}")
for pg, op, props, kw in cards:
    if not kw.get("key"):
        continue
    kop = kw.get("keyop", op)
    have = kmi_keys(kop)
    if have and mdext.parse_key(kw["key"]) not in have:
        hs = ", ".join("+".join(sorted(m) + [t]) for m, t in have)
        keyerr("keys", f"{pg}: card {op} shows key [{kw['key']}] but the add-on's key is {hs}")
    elif not have:
        info("keys", f"{pg}: card {op} key [{kw['key']}] is a modal / indirect key (no keymap item to compare)")
doc_ops = {o for _p, o, k in markers if k}
for op in sorted({k["idname"] for k in KMS} - set(snap.get("hidden", []))):
    if op not in doc_ops:
        ks = ", ".join(sorted({"+".join(sorted(m) + [t]) for m, t in kmi_keys(op)}))
        keyerr("keys", f"{op} has keys ({ks}) that no {{op=… key=…}} marker documents")

# 2.5 changelog
ver = snap.get("manifest", {}).get("version")
if os.path.exists(CHANGELOG):
    heads = re.findall(r"^## ([\d.]+)", open(CHANGELOG, encoding="utf-8").read(), re.M)
    if heads and ver and heads[0] != ver:
        err("changelog", f"CHANGELOG's newest heading is {heads[0]} but blender_manifest.toml says {ver}")
    built = os.path.join(ROOT, "manual", "changelog.html")
    if heads and os.path.exists(built) and f'id="v{heads[0].replace(".", "-")}"' not in open(built).read():
        err("changelog", f"manual/changelog.html has no section for {heads[0]} — rebuild the manual (tools/build_manual.py)")
    info("changelog", f"CHANGELOG: {len(heads)} versions, newest {heads[0] if heads else '?'}; manifest {ver}")
else:
    warn("changelog", f"no CHANGELOG at {CHANGELOG}")

# 2.6 names and words
BANNED = [(r"\bModPro\b", "old product name"), (r"\bMako Mod\b", "old wordmark"), (r"\bHard ?Ops\b", "competitor brand"),
          (r"\bMESHmachine\b|\bMeshMachine\b", "competitor brand"), (r"\bBox ?Cutter\b", "competitor brand"),
          (r"Maya-grade", "comparative claim"), (r"Apple-style", "third-party trademark"),
          (r"\b(?:modelling|colour|favourite|centre|neighbour|behaviour)s?\b", "UK spelling (we write US English)"),
          (r"\b(?:simply|just|easily|obviously|magic(?:al)?|revolutionary)\b", "banned word (voice & tone)"),
          (r"\bclick here\b", "banned phrase"), (r"\bSub-D\b", "write SubD (glossary)"),
          (r"(?<!\.)\.\.\.(?!\.)", "use … (style guide §2)"), (r"\bShift\+Alt\b|\bShift\+Ctrl\b|\bAlt\+Ctrl\b", "modifier order is Ctrl+Alt+Shift (style guide §5)"),
          (r"\bPgUp\b|\bPgDn\b", "write Page Up / Page Down (style guide §5)"), (r"\bright click\b", "write right-click (style guide §5)"),
          (r"\bMaya-grade\b", "comparative claim")]
for pg, txt in prose.items():
    t = re.sub(r"`[^`]*`", "", txt)
    t = mdext.OPMARK_RE.sub("", t)
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    for pat, why in BANNED:
        for m in re.finditer(pat, t, re.I if "UK" in why or "banned" in why else 0):
            line = t[:m.start()].count("\n") + 1
            err("words", f"{pg}:~{line}: '{m.group(0)}' — {why}")
    for m in re.finditer(r"\bMaya\b(?![-® ]style)(?!®)", t):
        ctx = t[max(0, m.start() - 40):m.end() + 40].replace("\n", " ")
        if "trademark" not in ctx and "Maya Keys" not in ctx and "Maya-style" not in ctx:
            warn("words", f"{pg}: 'Maya' outside 'Maya-style' / the trademark note: …{ctx}…")

# 2.7 built site: images and links
MAN = os.path.join(ROOT, "manual")
for f in glob.glob(os.path.join(MAN, "*.html")):
    h = open(f, encoding="utf-8").read()
    ids = set(re.findall(r'\sid="([^"]+)"', h))
    for src in re.findall(r'<img[^>]+src="([^"]+)"', h) + re.findall(r'url\((img/[^)]+)\)', h):
        if not src.startswith(("http", "data:")) and not os.path.exists(os.path.join(MAN, src)):
            err("site", f"{os.path.basename(f)}: missing image {src}")
    for href in re.findall(r'href="([^"]+)"', h):
        if href.startswith(("http", "mailto:", "#")) and not href.startswith("#"):
            continue
        path, _, frag = href.partition("#")
        if path and not path.startswith("assets/"):
            tgt = os.path.normpath(os.path.join(MAN, path))
            if not os.path.exists(tgt):
                if path.endswith(".pdf"):
                    warn("site", f"{os.path.basename(f)}: link to {path} (the PDF is built with --pdf)")
                else:
                    err("site", f"{os.path.basename(f)}: broken link {href}")
                continue
            if frag and tgt.endswith(".html") and f'id="{frag}"' not in open(tgt, encoding="utf-8").read():
                err("site", f"{os.path.basename(f)}: broken anchor {href}")
        elif frag and not path and frag not in ids:
            err("site", f"{os.path.basename(f)}: broken anchor #{frag}")

# 2.8 notes
for pg, pid, title in planned:
    info("planned", f"{pg}: 'Coming soon' section '{title}' (id {pid}) — fill it when the feature merges")
for pg, op, props, kw in cards:
    if kw.get("desc"):
        code = " ".join(OPS.get(op, {}).get("desc", "").split())
        info("override", f"{pg}: card {op} overrides the code tooltip. Code says now: \"{code[:220]}\" — drop desc= once the tooltip is fixed")

# ------------------------------------------------------------------ 3. report
n_tiles = len({(t[1], t[2]['idname'], json.dumps(t[2]['props'], sort_keys=True)) for t in TILES})
out = [f"# Manual sync report", "",
       f"Add-on: `{ADDON}` · read with: **{mode}** · version {ver} · {len(OPS)} operators · {n_tiles} panel tiles · "
       f"{len(KMS)} keymap items · {len(snap.get('new_tools', []))} NEW_TOOLS",
       f"Manual: {len(pages)} pages · {len(cards)} tool cards · {len(listed)} listed tools · {len(grids)} section grids · "
       f"{len(markers)} key markers", ""]
titles = {"missing": "Tools missing from the manual", "gone": "Manual mentions things that no longer exist",
          "keys": "Shortcuts that differ from the keymap", "changelog": "Changelog", "words": "Old names and banned words",
          "site": "Built site", "setup": "Setup", "static": "Static scan", "planned": "Coming-soon sections to fill",
          "override": "Tooltip overrides (code tooltip outdated)"}
for label, items in (("Errors", errors), ("Warnings", warns), ("Notes", infos)):
    out.append(f"## {label}: {len(items)}")
    cats = {}
    for c, m in items:
        cats.setdefault(c, []).append(m)
    for c, ms in cats.items():
        out.append(f"### {titles.get(c, c)} ({len(ms)})")
        out += [f"- {m}" for m in ms]
    out.append("")
out.append("RESULT: " + ("CLEAN" if not errors else f"{len(errors)} ERROR(S)"))
report = "\n".join(out)
print(report)
if a.out:
    open(a.out, "w").write(report + "\n")
sys.exit(1 if errors else 0)
