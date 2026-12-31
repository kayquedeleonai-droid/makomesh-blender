"""Builds the Mako Mesh user manual: manual/src/pages/*.md -> manual/*.html (static, offline, GitHub Pages ready),
plus print.html, a client-side search index, and optionally a PDF (needs Playwright + Chromium).

    python3 manual/src/build.py              (the usual way: refreshes the snapshot when Blender's bpy is there)
    python3 manual/src/tools/build_manual.py [--pdf] [--changelog /path/CHANGELOG.md]

Tool names, descriptions, icons and section colours come from manual/src/_data/addon.json (tools/addon_snapshot.py),
so the cards always say what the add-on says. Paths: MAKO_ADDON (default <repo>/modpro), MAKO_CHANGELOG (default
<repo>/CHANGELOG.md)."""
import os, re, sys, json, html, shutil, argparse, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import markdown
import mdext

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # <repo>/manual/src
MAN = os.path.dirname(SRC)                                                # <repo>/manual
ROOT = os.path.dirname(MAN)                                               # <repo>
BRAND = os.path.join(ROOT, "branding")
# pages that left the manual: a small page that sends old links and bookmarks on
REDIRECTS = {"sheet-rig.html": "index.html"}
ap = argparse.ArgumentParser()
ap.add_argument("--pdf", action="store_true")
ap.add_argument("--changelog", default=os.environ.get("MAKO_CHANGELOG", ""))
args = ap.parse_args()

# ------------------------------------------------------------------ static files
os.makedirs(os.path.join(MAN, "assets", "fonts"), exist_ok=True)
for f in ("manual.css", "manual.js"):
    shutil.copy(os.path.join(SRC, f), os.path.join(MAN, "assets", f))
# fonts and favicon already live in manual/assets (they come from the brand kit and rarely change)
if os.path.isdir(os.path.join(SRC, "img")):      # a clean copy: images removed from src/img leave the site too
    shutil.rmtree(os.path.join(MAN, "img"), ignore_errors=True)
    shutil.copytree(os.path.join(SRC, "img"), os.path.join(MAN, "img"))
open(os.path.join(MAN, ".nojekyll"), "w").close()

SNAP = json.load(open(os.path.join(SRC, "_data", "addon.json")))
TOK = json.load(open(os.path.join(SRC, "_data", "mako-tokens.json")))
VERSION = SNAP.get("manifest", {}).get("version", "?")
BLENDER_MIN = SNAP.get("manifest", {}).get("blender_version_min", "4.2.0")
BLENDER_TESTED = SNAP.get("blender", "?").split(" ")[0]
OPS = SNAP["operators"]
# tooltips shown instead of the add-on's while its text is outdated (keys starting with "_" are notes)
DESC_FIX = {k: v for k, v in json.load(open(os.path.join(SRC, "_data", "desc_overrides.json"))).items()
            if not k.startswith("_")} if os.path.exists(os.path.join(SRC, "_data", "desc_overrides.json")) else {}
CAT_OF_SEC = {t["section"]: t["key"] for t in SNAP["tabs"]}
TAB_NAME = {t["section"]: t["name"] for t in SNAP.get("tabs_all", SNAP["tabs"])}
PANEL = SNAP.get("panel", {})          # the A2 panel as it shows: {section: {"object"|"edit": [[family, [tiles]]]}}
MORE_NAME = {"sim": "Simulation", "medida": "Measure", "acabamento": "Finish", "biblioteca": "Library",
             "editar": "Edit", "origem": "Origin", "visual": "Display", "simetria": "Symmetry", "sculpt": "Sculpt",
             "rig": "Rig", "natureza": "Nature"}
SECTION_IDS = {"modpro.section", "modpro.section_outline"}
EXTRA_SECS = {"sim", "rig", "natureza", "sculpt"}
CAT_COLOR = {k: v["ui"] for k, v in TOK["category"].items()}
CAT_LIGHT = {k: v["on_light"] for k, v in TOK["category"].items()}
PAGE_SEC = {"finish": "acabamento", "edit": "editar", "origin": "origem", "display": "visual", "library": "biblioteca",
            "sim": "sim", "sculpt": "sculpt"}

# ------------------------------------------------------------------ icons (from the add-on's icon_paths.py)
import importlib.util
ADDON = os.environ.get("MAKO_ADDON", os.path.join(ROOT, "modpro"))
_sp = importlib.util.spec_from_file_location("icon_paths", os.path.join(ADDON, "icon_paths.py"))
IP = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(IP)


def icon_svg(path, cls="i"):
    if not path:
        return ""
    return (f'<svg class="{cls}" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" '
            f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="{html.escape(path)}"/></svg>')


def cat_icon(cat):
    if cat in IP.CATEGORIES:
        return IP.CATEGORIES[cat][1]
    if cat in PAGE_SEC:
        return IP.KEYS.get("sec_" + PAGE_SEC[cat])
    return {"brand": IP.TOOLS.get("History"), "history": IP.TOOLS.get("History"), "workflow": IP.TOOLS.get("Search"),
            "prefs": IP.TOOLS.get("Settings")}.get(cat)


# ------------------------------------------------------------------ tiles index
TILES = []          # (mode, sec, group, tile): the A2 panel's tiles (names as the panel shows them) when the
for mode in ("object", "edit"):      # snapshot has them, else the sidebar's sections
    if PANEL:
        for sec, r in PANEL.items():
            for fam, ts in r.get(mode, []):
                for t in ts:
                    TILES.append((mode, sec, fam, t))
        continue
    for sec, r in SNAP[f"tiles_{mode}"].items():
        for g in r.get("groups", []):
            for t in g["tiles"]:
                TILES.append((mode, sec, g["title"], t))


def sec_color(sec):
    if sec in CAT_OF_SEC and CAT_OF_SEC[sec] in CAT_COLOR:   # tabs keyed by a design category
        c = CAT_OF_SEC[sec]
        return CAT_COLOR[c], CAT_LIGHT[c]
    col = SNAP["tiles_object"].get(sec, {}).get("color", "#9ea4ad")
    return col, darken_for_light(col)


def darken_for_light(h):
    import colorsys
    hh = h.lstrip('#'); r, g, b = (int(hh[i:i + 2], 16) / 255 for i in (0, 2, 4))
    H_, L_, S_ = colorsys.rgb_to_hls(r, g, b)
    return '#%02x%02x%02x' % tuple(round(x * 255) for x in colorsys.hls_to_rgb(H_, min(L_, 0.38), S_))


for _k, _sec in PAGE_SEC.items():
    _c = SNAP["tiles_object"].get(_sec, {}).get("color", "#9ea4ad")
    CAT_COLOR[_k], CAT_LIGHT[_k] = _c, darken_for_light(_c)
for _k in ("brand", "history", "workflow", "prefs"):
    CAT_COLOR[_k], CAT_LIGHT[_k] = "#3d7bff", "#2563eb"


def where_of(sec, mode_set):
    if sec in SECTION_IDS:
        sec = "cortes"
    if sec in TAB_NAME:
        w = f"{TAB_NAME[sec]} tab"
    else:
        w = f"More › {MORE_NAME.get(sec, sec)}"
    if mode_set == {"edit"}:
        w += " · Edit Mode"
    return w


def find_tile(op, props=None):
    props = props or {}
    hits = [(m, s, g, t) for (m, s, g, t) in TILES if t["idname"] == op and
            all(t["props"].get(k) == v for k, v in props.items())]
    if not hits:
        return None
    # prefer a main tab section, then object mode
    hits.sort(key=lambda h: (h[1] not in CAT_OF_SEC, h[0] != "object"))
    m, s, g, t = hits[0]
    if op in SECTION_IDS:
        s = "cortes"
    modes = {h[0] for h in hits if h[1] == hits[0][1]}
    return {"sec": s, "group": g, "tile": t, "modes": modes, "all_secs": sorted({h[1] for h in hits})}


SAN = [(r"\s*\((?:HardOps|MeshMachine|Maya)\)", ""), (r"\s*\(like Maya\)", ""), (r",? like Maya's ([A-Z][\w ]+?)([.,]|$)", r"\2"),
       (r"\blike Maya's\s+", ""), (r"\(Maya's Y: re-enter the last tool\)", "(Y)"), (r"HardOps Sharpen: ", ""),
       (r"\bcentred\b", "centered"), (r"\bcentres\b", "centers"), (r"\bneighbours\b", "neighbors"),
       (r"\bneighbour\b", "neighbor"), (r"\bmodelling\b", "modeling"), (r"Apple-style", "Curvature-continuous"),
       (r"\(Maya B\)", "(B)"), (r"^Curves, like 3ds Max$", "Editable curves"), (r",? like 3ds Max", ""), (r"\s*\(like 3ds Max\)", ""), (r" ?\(Maya( [A-Z][\w ]*)?\)", "")]


def sanitize(desc, label=""):
    d = " ".join((desc or "").split())
    for a, b in SAN:
        d = re.sub(a, b, d)
    # drop a leading "Tool Name:" / "Tool Name (X):" / "A -> B:" that repeats the title
    d = re.sub(r"^(?:[A-Z][\w+/ ]*?|[\w ]+ -> [\w ]+)(?: \([^)]*\))?: (?=[a-z])", "", d) if label and (
        d.lower().startswith(label.lower().split(" (")[0].lower()) or "->" in d.split(":")[0]) else d
    d = d.replace(" -> ", " → ").replace("->", "→")
    return d[:1].upper() + d[1:] if d else d


def kbd(s):
    def one(m):
        txt = m.group(1)
        alts = [a.strip() for a in txt.split(" / ")]
        out = []
        for a in alts:
            parts = re.split(r"\+(?=.)", a) if a not in ("+", "Shift++") else [a]
            out.append('<span class="kc">' + "".join(f"<kbd>{html.escape(p)}</kbd>" for p in parts) + "</span>")
        return '<span class="slash">/</span>'.join(out)
    return mdext.KBD_RE.sub(one, s)


def md(text):
    text = mdext.OPMARK_RE.sub("", text)
    text = kbd(text)
    h = markdown.markdown(text, extensions=["tables", "attr_list", "fenced_code", "md_in_html", "sane_lists"])
    # figures: an image alone in a paragraph, title = caption, {.narrow} etc. = figure classes
    def fig(m):
        a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        cls = ("shot " + a.get("class", "")).strip()
        cap = f"<figcaption>{a['title']}</figcaption>" if a.get("title") else ""
        return (f'<figure class="{cls}"><a href="{a["src"]}" class="zoom"><img alt="{a.get("alt", "")}" src="{a["src"]}" '
                f'loading="lazy"></a>{cap}</figure>')
    h = re.sub(r'<p><img ([^>]*?)\s*/?></p>', fig, h)
    h = h.replace("<table>", '<div class="tw"><table>').replace("</table>", "</table></div>")
    return h


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ------------------------------------------------------------------ blocks
def tool_card(args_s, body, page_cat):
    pos, kw = mdext.parse_attrs(args_s)
    op = pos[0]
    props = {k: v for k, v in kw.items() if k not in ("key", "title", "where", "id", "cat", "desc", "keyop")}
    ft = find_tile(op, props)
    t = ft["tile"] if ft else None
    title = kw.get("title") or (t["text"] if t else OPS.get(op, {}).get("label", op))
    desc = (t.get("desc") if t and t.get("desc") else "") or OPS.get(op, {}).get("desc", "")
    # prefer the operator description when longer (the tile tip can be a one-liner)
    od = OPS.get(op, {}).get("desc", "")
    if len(od) > len(desc):
        desc = od
    desc = kw["desc"] if kw.get("desc") else DESC_FIX.get(op) or sanitize(desc, title)
    if ft:
        col, coll = sec_color(ft["sec"])
        where = kw.get("where") or where_of(ft["sec"], ft["modes"])
        ip = t.get("icon_path")
    else:
        cat = kw.get("cat", page_cat)
        col, coll = (CAT_COLOR.get(cat), CAT_LIGHT.get(cat)) if cat in CAT_COLOR else ("#3d7bff", "#2563eb")
        where = kw.get("where", "")
        ip = None
    if not ip:
        ip = cat_icon(page_cat) or IP.TOOLS.get("History")
    tid = kw.get("id") or "tool-" + op.split(".", 1)[1] + ("-" + "-".join(v.lower() for v in props.values()) if props else "")
    keys = kbd("[[" + kw["key"] + "]]") if kw.get("key") else ""
    extra = ""
    if ft and len(ft["all_secs"]) > 1:
        others = [where_of(s, {"object"}) for s in ft["all_secs"] if s != ft["sec"]]
        extra = ' <span class="also">also in ' + ", ".join(others) + "</span>"
    out = [f'<section class="tool" id="{tid}" style="--cat:{col};--cat-l:{coll}" data-op="{op}">',
           f'<header><span class="ticon">{icon_svg(ip)}</span><div class="tt"><h3>{html.escape(title)}</h3>'
           f'<p class="where">{html.escape(where)}{extra}</p></div>{f"<span class=tkeys>{keys}</span>" if keys else ""}</header>']
    if desc:
        out.append(f'<p class="what">{html.escape(desc)}</p>')
    out.append(md("\n".join(body)))
    out.append("</section>")
    return "\n".join(out), (tid, title)


def tools_grid(args_s, body):
    pos, kw = mdext.parse_attrs(args_s)
    items = []
    if "section" in kw:
        sec = kw["section"]
        mode = kw.get("mode", "object")
        r = SNAP[f"tiles_{mode}"].get(sec, {})
        want = set(g.strip() for g in kw.get("groups", "").split(",") if g.strip())
        skip = set(kw.get("skip", "").split(","))
        groups = r.get("groups", [])
        if sec in PANEL:            # the families exactly as the panel shows them
            groups = [{"title": fam, "tiles": ts} for fam, ts in PANEL[sec].get(mode, [])]
        elif sec == "criar":          # the panel shows Create in four families
            fam = {}
            for g in groups:
                for t in g["tiles"]:
                    f = ("Primitives" if t["idname"] == "modpro.add" else "SDF Blend" if t["idname"].startswith("modpro.sdf")
                         else "Splines" if t["text"].startswith("Spline ") or t["text"] in ("Line", "Arc", "Helix") else "Shapes")
                    fam.setdefault(f, []).append(t)
            groups = [{"title": f, "tiles": fam[f]} for f in ("Primitives", "Shapes", "SDF Blend", "Splines") if f in fam]
        if sec == "medida" and sec not in PANEL:      # units are the settings strip; the section cut lives in Cuts
            groups = [dict(g, tiles=[t for t in g["tiles"] if t["idname"] not in SECTION_IDS]) for g in groups]
        for g in groups:
            head = re.sub(r"\s*\(.*\)$", "", g["title"] or "")
            if want and head not in want:
                continue
            ts = [t for t in g["tiles"] if t["idname"] not in skip]
            if ts:
                items.append((head or MORE_NAME.get(sec, TAB_NAME.get(sec, "")), re.search(r"\((.*)\)$", g["title"] or ""), sec, ts))
    else:
        ts = []
        for ln in body:
            ln = ln.strip()
            if not ln:
                continue
            p2, k2 = mdext.parse_attrs(ln)
            ft = find_tile(p2[0], k2)
            if ft:
                ts.append((ft["sec"], ft["tile"]))
            else:
                ts.append((None, {"text": OPS.get(p2[0], {}).get("label", p2[0]), "idname": p2[0], "props": k2,
                                  "icon_path": None, "desc": ""}))
        items.append((kw.get("title", ""), None, None, [t for _s, t in ts]))
        secs = [s for s, _t in ts]
    out = ['<div class="tgrid">']
    for head, hint, sec, ts in items:
        if head:
            out.append(f'<h4 class="tg-h">{html.escape(head)}' + (f' <span>· {html.escape(hint.group(1))}</span>' if hint else "") + "</h4>")
        def dsc(t):
            if t["idname"] in DESC_FIX:
                return DESC_FIX[t["idname"]]
            d = t.get("desc") or ""
            od = OPS.get(t["idname"], {}).get("desc", "")
            return sanitize(od if len(od) > len(d) else d, t["text"])
        ds = [dsc(t) for t in ts]
        shared = len(ts) >= 3 and len(set(ds)) == 1
        if shared:
            out.append(f'<p class="tg-d">{html.escape(ds[0])}</p>')
        out.append('<ul class="tg chips">' if shared else '<ul class="tg">')
        for i, t in enumerate(ts):
            s_ = sec or (secs[i] if not sec and i < len(secs) else None)
            col, coll = sec_color(s_) if s_ else ("#3d7bff", "#2563eb")
            ip = t.get("icon_path") or (cat_icon(CAT_OF_SEC.get(s_)) if s_ else None)
            span = "" if shared else f'<span>{html.escape(ds[i])}</span>'
            out.append(f'<li style="--cat:{col};--cat-l:{coll}" data-op="{t["idname"]}"><span class="ticon sm">{icon_svg(ip)}</span>'
                       f'<div><b>{html.escape(t["text"])}</b>{span}</div></li>')
        out.append("</ul>")
    out.append("</div>")
    return "\n".join(out)


def callout(kind, args_s, body):
    _p, kw = mdext.parse_attrs(args_s)
    labels = {"tip": "Tip", "note": "Note", "warn": "Watch out", "planned": "Coming soon"}
    icons = {"tip": "M12 3a6 6 0 0 0-3.5 10.9V16h7v-2.1A6 6 0 0 0 12 3Z M9.5 19h5 M10.5 21.5h3",
             "note": "M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 1 0 0-17Z M12 11v5.5 M12 7.6v.1",
             "warn": "M12 3.5L21.5 20h-19Z M12 10v4.5 M12 17.3v.1",
             "planned": "M12 3.5a8.5 8.5 0 1 0 0 17a8.5 8.5 0 1 0 0-17Z M12 7.5V12l3 2"}
    title = kw.get("title", labels[kind])
    pid = f' id="planned-{kw["id"]}" data-planned="{kw["id"]}"' if kind == "planned" and "id" in kw else ""
    return (f'<aside class="co co-{kind}"{pid}><div class="co-h">{icon_svg(icons[kind])}<b>{html.escape(title)}</b>'
            + (' <span class="pill">Not in this version yet</span>' if kind == "planned" else "")
            + f'</div>{md(chr(10).join(body))}</aside>')


def sprite(args_s):
    pos, kw = mdext.parse_attrs(args_s)
    name = pos[0]
    src = os.path.join(ADDON, "explainers", name + ".png")
    if not os.path.exists(src):
        return ""
    os.makedirs(os.path.join(MAN, "img", "explainers"), exist_ok=True)
    shutil.copy(src, os.path.join(MAN, "img", "explainers", name + ".png"))
    from PIL import Image
    w, h = Image.open(src).size
    frames = max(1, round(w / (h * 1.6)))
    cap = kw.get("caption", "")
    return (f'<figure class="sprite"><div class="sp" style="--frames:{frames};background-image:url(img/explainers/{name}.png)"'
            f' role="img" aria-label="{html.escape(cap)}"></div>' + (f"<figcaption>{html.escape(cap)}</figcaption>" if cap else "")
            + "</figure>")


# ------------------------------------------------------------------ generated blocks
def gen_changelog():
    path = args.changelog or os.path.join(ROOT, "CHANGELOG.md")
    txt = open(path).read()
    txt = re.sub(r"^# .*\n", "", txt)
    parts = re.split(r"^## ", txt, flags=re.M)
    out = []
    for p in parts[1:]:
        head, _, body = p.partition("\n")
        ver = head.split(":")[0].strip()
        name = head.split(":", 1)[1].strip() if ":" in head else ""
        body = re.sub(r"\bModPro\b", "Mako", body)
        out.append(f'<section class="rel" id="v{slugify(ver)}"><h2><span class="ver">{html.escape(ver)}</span>'
                   + (f" {html.escape(name)}" if name else "") + f"</h2>{md(body)}</section>")
    return "\n".join(out)


def gen_prefs():
    rows = []
    names = {"GENERAL": "General", "KEYS": "Shortcuts", "SUPPORT": "Updates & Help"}
    for p in SNAP.get("preferences", []):
        if p["id"] in ("prefs_tab", "section_order"):
            continue
        dflt = p.get("default")
        if p["type"] == "ENUM":
            dn = next((i[1] for i in p.get("items", []) if i[0] == dflt), dflt)
            opts = "<ul class='opts'>" + "".join(f"<li><b>{html.escape(i[1])}</b> — {html.escape(i[2])}</li>" for i in p["items"]) + "</ul>"
        else:
            dn = {True: "On", False: "Off"}.get(dflt, dflt if dflt not in ("", None) else "empty")
            opts = ""
        rows.append(f"<tr><td><b>{html.escape(p['name'])}</b></td><td>{html.escape(str(dn))}</td>"
                    f"<td>{html.escape(sanitize(p['desc']))}{opts}</td></tr>")
    return ('<div class="tw"><table class="prefs"><thead><tr><th>Option</th><th>Default</th><th>What it does</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table></div>")


KEYNAME = {"QUOTE": "'", "SLASH": "/", "SPACE": "Space", "ONE": "1", "TWO": "2", "THREE": "3", "PAGE_UP": "Page Up",
           "PAGE_DOWN": "Page Down", "RIGHTMOUSE": "RMB", "LEFTMOUSE": "LMB", "MIDDLEMOUSE": "MMB"}


def kmi_str(k):
    parts = [m.title() for m in ("ctrl", "alt", "shift") if k.get(m)]
    key = KEYNAME.get(k["type"], k["type"].title() if len(k["type"]) > 2 else k["type"])
    if k["type"] == "SLASH" and k.get("shift"):
        return "?"
    return "+".join(parts + [key])


def gen_keymap():
    seen, rows = set(), []
    skip = set(SNAP.get("hidden", []))         # tools that left the panel keep their keymap only for old files
    for k in SNAP["keymaps"]:
        if k["idname"] in skip:
            continue
        key = (k["idname"], kmi_str(k), json.dumps(k["props"], sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        lab = OPS.get(k["idname"], {}).get("label", k["idname"])
        if k["idname"] == "wm.call_menu_pie":
            lab = "Mako pie menu"
        extra = ""
        if k["props"].get("op"):
            extra = {"EXTRUDE": "Extrude", "INSET": "Smart Inset", "BEVEL": "Bevel"}.get(k["props"]["op"], k["props"]["op"]) + " as a History step"
        elif k["idname"].endswith("smooth_preview"):
            extra = {"1": "Cage (smooth preview off)", "2": "Cage + Smooth", "3": "Smooth"}.get(k["props"].get("mode"), "") \
                if k["props"].get("level") == "0" else ("More levels" if k["props"].get("level") == "1" else "Fewer levels")
        elif k["idname"].endswith("marking_menu"):
            extra = "Modes ring" if k["props"].get("kind") == "MODES" else "Tools ring"
        where = k["keymap"]
        rows.append((where, kbd("[[" + kmi_str(k) + "]]"), html.escape(lab), html.escape(extra)))
    rows.sort(key=lambda r: ({"3D View": 0, "Object Mode": 1, "Mesh": 2, "Curve": 3}.get(r[0], 9), r[2]))
    body = "".join(f"<tr><td>{a}</td><td>{b}</td><td><b>{c}</b>{(' — ' + d) if d else ''}</td></tr>" for a, b, c, d in rows)
    return ('<div class="tw"><table class="keymap"><thead><tr><th>Keymap</th><th>Keys</th><th>Runs</th></tr></thead><tbody>'
            + body + "</tbody></table></div>")


ANATOMY = [  # (n, x%, y%, title, text) on img/panel/panel_black.png
    (1, 4, 8, "Header", "MAKO Mesh wordmark (click: About), Search, Update, Settings, Dock / Float, Collapse."),
    (2, 4, 22, "Pivot card", "Pivot (origin, 3D cursor), Mirror X Y Z, Apply L R S; View, Snap, Flatten (Edit Mode), Gizmo, Align. A corner wedge = more options."),
    (3, 4, 36.5, "Favorites", "Eight fixed slots: drag any tool here, keys 1–8 run them. Hover the row for your favorite sets."),
    (4, 4, 51, "Tabs", "Create · Curves · Cuts · Finish · Retopo · Measure, then Origin · Edit · Deform · Display · Library."),
    (5, 4, 74, "Tool grid", "Two rows of tiles; “+N More” shows every family of the tab. Grey = needs a selection or another mode. Hover a tile: the tip line says what it does and its key."),
    (6, 4, 92, "History bar", "The steps of the active part. Click it to open the History card."),
]


def gen_anatomy():
    pins = "".join(f'<span class="pin" style="left:{x}%;top:{y}%">{n}</span>' for n, x, y, _t, _d in ANATOMY)
    legend = "".join(f"<li><span class='pin'>{n}</span><div><b>{t}</b><span>{d}</span></div></li>" for n, _x, _y, t, d in ANATOMY)
    return (f'<div class="anatomy"><div class="an-img"><img src="img/panel/panel_black.png" alt="The Mako panel, Black tone">'
            f'{pins}</div><ol class="an-legend">{legend}</ol></div>')


GEN = {"changelog": gen_changelog, "prefs": gen_prefs, "keymap": gen_keymap, "anatomy": gen_anatomy}


# ------------------------------------------------------------------ pages
pages = []
for fn in sorted(os.listdir(os.path.join(SRC, "pages"))):
    if not fn.endswith(".md"):
        continue
    meta, text = mdext.split_front(open(os.path.join(SRC, "pages", fn)).read())
    meta.setdefault("slug", re.sub(r"^\d+-", "", fn[:-3]))
    meta["file"] = "index.html" if meta["slug"] == "index" else meta["slug"] + ".html"
    pages.append((meta, text))

SEARCH = []


def render_page(meta, text):
    cat = meta.get("cat", "")
    out, toc, tools = [], [], []
    for item in mdext.blocks(text):
        if item[0] == "text":
            h = md(item[1])
            out.append(h)
        else:
            _b, kind, a, body = item
            if kind == "tool":
                h, t = tool_card(a, body, cat); out.append(h); tools.append(t)
            elif kind == "tools":
                out.append(tools_grid(a, body))
            elif kind in ("tip", "note", "warn", "planned"):
                out.append(callout(kind, a, body))
            elif kind == "sprite":
                out.append(sprite(a))
            elif kind == "generated":
                out.append(GEN[a.strip()]())
    body = "\n".join(out)

    # ids on h2/h3 (not tool cards' h3, they have section ids)
    used = set()

    def add_id(m):
        lvl, inner = m.group(1), m.group(2)
        txt = re.sub("<[^>]+>", "", inner)
        i = slugify(txt) or "s"
        while i in used:
            i += "-x"
        used.add(i)
        if lvl == "2":
            toc.append((i, txt))
        return f'<h{lvl} id="{i}"><a class="anchor" href="#{i}" aria-hidden="true">#</a>{inner}</h{lvl}>'
    body = re.sub(r"<h([23])>(.*?)</h\1>", add_id, body)
    return body, toc, tools


NAV_ORDER = ["Start", "Modeling", "Retopology", "Pipeline", "Workflow", "Reference"]
built = []
for meta, text in pages:
    body, toc, tools = render_page(meta, text)
    built.append((meta, body, toc, tools))


def nav_html(cur):
    groups = {}
    for meta, _b, _t, _tl in built:
        groups.setdefault(meta.get("group", "Reference"), []).append(meta)
    out = ['<nav class="side" aria-label="Manual">']
    for g in NAV_ORDER + [g for g in groups if g not in NAV_ORDER]:
        if g not in groups:
            continue
        out.append(f'<div class="ng"><p>{g}</p><ul>')
        for m in groups[g]:
            c = m.get("cat", "")
            col = CAT_COLOR.get(c, "var(--brand)")
            dot = f'<i style="--c:{col};--cl:{CAT_LIGHT.get(c, "var(--brand)")}"></i>'
            act = ' aria-current="page" class="on"' if m["file"] == cur else ""
            out.append(f'<li><a href="{m["file"]}"{act}>{dot}{html.escape(m["title"])}</a></li>')
        out.append("</ul></div>")
    out.append("</nav>")
    return "\n".join(out)


LOCKUP_D = open(os.path.join(BRAND, "mako-lockup-dark.svg")).read()
LOCKUP_L = open(os.path.join(BRAND, "mako-lockup-light.svg")).read()


def strip_size(svg, cls):
    return re.sub(r'<svg ([^>]*?)width="\d+" height="\d+"', rf'<svg class="{cls}" \1', svg, count=1)


TEMPLATE = open(os.path.join(SRC, "template.html")).read()
for idx, (meta, body, toc, tools) in enumerate(built):
    prev_ = built[idx - 1][0] if idx > 0 else None
    next_ = built[idx + 1][0] if idx + 1 < len(built) else None
    pn = '<nav class="pn">'
    if prev_:
        pn += f'<a class="prev" href="{prev_["file"]}"><span>Previous</span>{html.escape(prev_["title"])}</a>'
    if next_:
        pn += f'<a class="next" href="{next_["file"]}"><span>Next</span>{html.escape(next_["title"])}</a>'
    pn += "</nav>"
    toc_h = ""
    if len(toc) > 1:
        toc_h = '<aside class="toc"><p>On this page</p><ul>' + "".join(
            f'<li><a href="#{i}">{html.escape(t)}</a></li>' for i, t in toc) + "</ul></aside>"
    c = meta.get("cat", "")
    hero_ic = icon_svg(cat_icon(c)) if c in CAT_COLOR else ""
    page = (TEMPLATE.replace("{{title}}", html.escape(meta["title"]))
            .replace("{{summary}}", html.escape(meta.get("summary", "")))
            .replace("{{nav}}", nav_html(meta["file"]))
            .replace("{{toc}}", toc_h)
            .replace("{{body}}", body)
            .replace("{{pn}}", pn)
            .replace("{{version}}", VERSION).replace("{{blender_min}}", BLENDER_MIN).replace("{{blender_tested}}", BLENDER_TESTED)
            .replace("{{lockup_dark}}", strip_size(LOCKUP_D, "lk lk-d")).replace("{{lockup_light}}", strip_size(LOCKUP_L, "lk lk-l"))
            .replace("{{cat}}", c).replace("{{cat_color}}", CAT_COLOR.get(c, "#3d7bff")).replace("{{cat_light}}", CAT_LIGHT.get(c, "#2563eb"))
            .replace("{{hero_icon}}", hero_ic).replace("{{year}}", str(datetime.date.today().year)))
    open(os.path.join(MAN, meta["file"]), "w").write(page)
    # search entries: page, its h2 sections, its tool cards
    body_s = re.sub(r'<a class="anchor"[^>]*>#</a>', "", body)
    plain = re.sub(r"<[^>]+>", " ", body_s)
    plain = html.unescape(re.sub(r"\s+", " ", plain))
    SEARCH.append({"t": meta["title"], "u": meta["file"], "k": "page", "x": meta.get("summary", "") + " " + plain[:400]})
    secs = re.split(r'(?=<h2 id=")', body_s)
    for s in secs[1:]:
        m = re.match(r'<h2 id="([^"]+)">(.*?)</h2>', s)
        if m:
            txt = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)))
            SEARCH.append({"t": re.sub(r"<[^>]+>|#", "", m.group(2)).strip(), "u": f'{meta["file"]}#{m.group(1)}',
                           "k": meta["title"], "x": txt[:300]})
    for tid, title in tools:
        m = re.search(rf'<section class="tool" id="{re.escape(tid)}".*?</section>', body_s, re.S)
        txt = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(0)))) if m else ""
        SEARCH.append({"t": title, "u": f'{meta["file"]}#{tid}', "k": "tool · " + meta["title"], "x": txt[:300]})
    # auto grid tiles are searchable too
    for m in re.finditer(r'<li style="[^"]*" data-op="([^"]+)"><span class="ticon sm">.*?</span><div><b>(.*?)</b>(?:<span>(.*?)</span>)?', body, re.S):
        SEARCH.append({"t": html.unescape(m.group(2)), "u": meta["file"], "k": "tool · " + meta["title"], "x": html.unescape(m.group(3) or "")[:200]})
open(os.path.join(MAN, "assets", "search-index.js"), "w").write("window.MAKO_INDEX=" + json.dumps(SEARCH, separators=(",", ":")) + ";")
print(f"built {len(built)} pages, {len(SEARCH)} search entries")

# ------------------------------------------------------------------ redirects of pages that left the manual
for old, new in REDIRECTS.items():
    open(os.path.join(MAN, old), "w").write(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
        f'<meta http-equiv="refresh" content="0; url={new}"><link rel="canonical" href="{new}">'
        f'<title>Mako Mesh Manual</title></head><body><p>This page is no longer part of the manual. '
        f'<a href="{new}">Go to the manual</a>.</p></body></html>\n')

# ------------------------------------------------------------------ print / PDF
if True:                      # print.html is always built (one page, the whole manual); the PDF only with --pdf
    parts = []
    for meta, body, _toc, _t in built:
        parts.append(f'<article class="pp" id="p-{meta["slug"]}"><h1 class="ph">{html.escape(meta["title"])}</h1>{body}</article>')
    pr = open(os.path.join(SRC, "print.html")).read()
    pr = (pr.replace("{{body}}", "\n".join(parts)).replace("{{version}}", VERSION)
          .replace("{{lockup_light}}", strip_size(LOCKUP_L, "lk")).replace("{{lockup_dark}}", strip_size(LOCKUP_D, "lk")).replace("{{blender_tested}}", BLENDER_TESTED)
          .replace("{{blender_min}}", BLENDER_MIN).replace("{{date}}", datetime.date.today().strftime("%B %Y"))
          .replace("{{toc}}", "".join(f'<li><a href="#p-{m["slug"]}">{html.escape(m["title"])}</a></li>' for m, _b, _t, _tl in built)))
    open(os.path.join(MAN, "print.html"), "w").write(pr)
    print("print.html written")
if args.pdf:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page()
            pg.goto("file://" + os.path.join(MAN, "print.html"))
            pg.wait_for_timeout(800)
            pg.pdf(path=os.path.join(MAN, f"Mako-Mesh-Manual-{VERSION}.pdf"), format="A4", print_background=True,
                   display_header_footer=True, header_template="<span></span>",
                   footer_template='<div style="font:8px Inter,sans-serif;color:#7a808a;width:100%;padding:0 14mm;display:flex;justify-content:space-between">'
                                   f'<span>Mako Mesh {VERSION} · User Manual</span><span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>',
                   margin={"top": "14mm", "bottom": "16mm", "left": "14mm", "right": "14mm"})
            b.close()
        print("pdf written")
    except Exception as e:
        print("PDF skipped:", e)
