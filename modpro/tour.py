# Mako Mesh — First-run tour and What's New card
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""First-run tour and "What's new".

Right after Mako is installed, the tour is laid over the 3D view, once: a welcome card, the header, the Pivot card
(two cards), favorites 1–8 and favorite sets, one card for each tab of the panel (its two rows, read at import), then
the History, Search and where to get help. Next / Back / Skip (Enter, ← →, Esc), or click a dot to jump. After an
update, one card lists the top lines of the new version's changelog instead. Both can be opened again any time
(modpro.tour, mode TOUR or WHATS_NEW).

Every picture is drawn by the panel's own code (panel_a2: tabs, tiles, Pivot card, drawers, History rows) with the
live data of this Blender, so a card shows exactly what the panel shows: the same glyphs, colours, names and order.

The flags live in the onboarding store (gxui: a small JSON file next to the Mako settings), so they survive Blender
restarts and add-on updates: "tour_done" (the version the tour was finished or skipped in) and "seen_version" (the
last version whose What's new was shown)."""

import os
import time
from contextlib import contextmanager

import bpy
from bpy.props import EnumProperty

from . import gxui as U

# One card per part of the panel, top to bottom, then one per tab in the panel's order (panel_a2.ALL_CATS).
# key: the picture (_illustration) · sec: the tab it explains · names: (tab section, tile name) of every panel tool
# the text names (tests/test_v84_tour_truth.py checks each one is a tile of that tab) · keys: (combo, what) chips.
# The cards before and after the tab cards. "{tabs}" in a text: how many tabs the panel has (read at import).
_BEFORE = (
    dict(key="intro", kicker="Welcome", title="Mako Mesh: hard-surface modeling in one panel",
         body="The Mako panel sits in the corner of your 3D view. Top to bottom: the header, the Pivot card, your "
              "8 favorites, {tabs} tabs of tools in the order of the job, and the History of the selected part. "
              "This tour shows each part in turn. Esc skips it; Display › Help › Take the Tour brings it back.",
         names=(("visual", "Take the Tour"),),
         keys=(("Ctrl+Shift+Alt+Space", "show / hide the panel"), ("← →", "next / back"), ("Esc", "skip"))),
    dict(key="header", kicker="The header", title="Fold, About, Search and the panel's place",
         body="Click the fin to fold the panel down to the header and the Pivot card; click it again for the tools. "
              "Click MAKO Mesh for About: What's New, the Shortcut Sheet, this tour, Profiles and updates. On the "
              "right: Search, Update, Settings, Float / Dock and Collapse, which tucks the panel into a tab on the "
              "edge of the view.",
         keys=(("Alt+Space", "search"), ("Ctrl+Shift+Alt+Space", "show / hide"))),
    dict(key="pivot1", kicker="Pivot card · row 1", title="Origin, 3D cursor, mirror and apply",
         body="The Pivot card stays on top whatever the tab. Origin moves the part's origin and Cursor the 3D cursor: "
              "to the center, base, top, selection or world. Mirror X, Y, Z mirrors the part across its own axis; "
              "the cell before them holds Bisect, Flip side and Around. Apply L, R, S bakes location, rotation or "
              "scale. A small corner wedge means the button has more options.",
         keys=(("RMB", "options of a button"),)),
    dict(key="pivot2", kicker="Pivot card · row 2", title="View, snap, flatten, gizmo and align",
         body="View switches Wire, Solid and X-Ray (right-click: Material, Rendered, select through). Snap is split: "
              "the magnet turns snapping on or off, the right half picks Vertex, Edge, Face and more. Flatten "
              "presses points flat in Edit Mode. Gizmo sets the move / scale axes: Fit, Normal, Local or Global. "
              "Align lines parts up or spreads them evenly.",
         keys=(("Shift+Tab", "snap on / off"), ("Z", "shading pie"), ("Alt+Z", "X-Ray"))),
    dict(key="favs", kicker="Favorites", title="Your 8 favorite tools, on keys 1–8",
         body="Put the tools you use most in the 8 slots under the Pivot card: drag a tool there, or press Ctrl+1–8 "
              "on it in Search. Keys 1–8 then run them over any 3D view; in Edit Mode 1/2/3 stay vertex / edge / "
              "face. The small number in each slot is its key. Right-click a slot to remove it, drag to reorder.",
         keys=(("1–8", "run a favorite"), ("Ctrl+1–8", "in Search: make it a favorite"))),
    dict(key="favsets", kicker="Favorite sets", title="One set of favorites per job",
         body="Hover the favorites row: a pill shows the active set. Click it for the sets drawer: load a set "
              "(Hard-surface and Retopo come built in), Update it, Save as new, Import or Export them for your team. "
              "Right-click a set to rename or delete it, or tag it Use in Edit Mode: it then loads by itself when "
              "you press Tab, and your other favorites come back after.",
         keys=(("Tab", "an Edit Mode set loads"),)),
)

_AFTER = (
    dict(key="history", kicker="History", title="Every Mako edit stays editable",
         body="Mako edits become steps in the History at the bottom of the panel. Click it to open the steps of the "
              "selected part. Pick a step to change its values in its balloon; hover one to see the part at that "
              "step. Drag a step to reorder it, the eye turns it off, × deletes it. Record turns hand edits into a "
              "step. Delete History asks twice.",
         keys=(("Del", "delete the step under the mouse"), ("RMB", "rename, Bake up to Here…"))),
    dict(key="search", kicker="Search", title="Find any tool by name",
         body="Press Alt+Space over the 3D view, or click Search in the header, and type a few letters: bevel, loop, "
              "cut. Enter runs the highlighted tool and Ctrl+1–8 makes it a favorite. In the panel, hover any tile: "
              "the tip line under the grid says its name, what it does and its key.",
         keys=(("Alt+Space", "search"), ("Enter", "run"), ("Ctrl+1–8", "favorite"))),
    dict(key="help", kicker="Help", title="Help is always one click away",
         body="Hold ? (or F1) for every Mako key of the mode you are in; a quick tap pins the sheet. Display › Help "
              "has Take the Tour, Shortcut Sheet, Edit Keys, Report a Bug, Contact Us and Updates. Click MAKO Mesh "
              "in the header for What's New. That's it: start with Create, then Edit and Hard S.",
         names=(("visual", "Take the Tour"), ("visual", "Shortcut Sheet"), ("visual", "Edit Keys"),
                ("visual", "Report a Bug"), ("visual", "Contact Us"), ("visual", "Updates")),
         keys=(("?", "hold: shortcut sheet"), ("F1", "the same"))),
)

# One card per tab, by section key, in the panel's order (panel_a2.CATS + CATS2). A tab of the panel that has no
# text here (a new one) still gets a card made from its purpose line and its families (_tab_card), so the tour
# always covers every tab and never names one the panel doesn't have.
TAB_CARDS = {
    "criar": dict(title="Create: block out the part",
         body="Where every part starts. Primitives: Cube, Cylinder, Sphere, Plane, Torus. Parts: Bolt, Nut, Rivet, "
              "Vent, Slot, Spring; right-click a Bolt, Nut or Rivet for its M size, head and shaft. Draw a shape: "
              "Polygon, Rectangle or Circle drawn on the ground or a face, then pulled up. SDF Blend melts parts "
              "into one smooth form, like clay.",
         names=(("criar", "Cube"), ("criar", "Cylinder"), ("criar", "Sphere"), ("criar", "Plane"), ("criar", "Torus"),
                ("criar", "Bolt"), ("criar", "Nut"), ("criar", "Rivet"), ("criar", "Vent"), ("criar", "Slot"),
                ("criar", "Spring"), ("criar", "Polygon"), ("criar", "Rectangle"), ("criar", "Circle"),
                ("criar", "SDF Blend")),
         keys=(("Tab", "in Edit Mode: adds into the mesh"),)),
    "curvas": dict(title="Curves: profiles and paths",
         body="Build round and long parts from curves. Curves adds a Circle Curve, Line Curve, Rect Curve or "
              "Polygon Curve to draw from. Lathe spins a profile around an axis; Loft builds a surface through "
              "profiles. Sweep a profile: "
              "Tube, I-Beam, L Angle, U Channel or Rail along a path. Along a curve: Curve Array, Draw Pipe, "
              "Draw Cable. They stay live: edit the curve later.",
         names=(("curvas", "Circle Curve"), ("curvas", "Line Curve"), ("curvas", "Rect Curve"),
                ("curvas", "Polygon Curve"), ("curvas", "Lathe"), ("curvas", "Loft"), ("curvas", "Tube"),
                ("curvas", "I-Beam"), ("curvas", "L Angle"), ("curvas", "U Channel"), ("curvas", "Rail"),
                ("curvas", "Curve Array"), ("curvas", "Draw Pipe"), ("curvas", "Draw Cable")),
         keys=()),
    "cortes": dict(title="Cuts: holes and slots",
         body="Draw Cutter: draw a box, circle, polygon or lasso on a face and pull its depth; the cut stays live "
              "(Adjust Cutter changes it later). Instant Cut cuts through at once. Cutters adds Cube, Cylinder, "
              "Slot or Sphere cutters; Apply Cuts bakes them. Clean up: Boolean Cleanup, Quad Cage. Also Emboss "
              "and section views.",
         names=(("cortes", "Draw Cutter"), ("cortes", "Adjust Cutter"), ("cortes", "Instant Cut"),
                ("cortes", "Apply Cuts"), ("cortes", "Boolean Cleanup"), ("cortes", "Quad Cage"),
                ("cortes", "Emboss")),
         keys=(("M", "cut mode"), ("T", "through all"), ("Alt+Shift+R", "Repeat Cut"))),
    "acabamento": dict(title="Hard S: details, bevels, SubD and export",
         body="Stencils places a vent, screw or panel where you point; Pattern Fill covers faces; "
              "Surface Grip adds relief with no geometry; Panel Line draws grooves. Sharpen marks hard edges and "
              "adds a live bevel in one step. Bevel & fillet: Variable Bevel, Vertex Bevel, To Fillet, To Chamfer. SubD: "
              "Support Loops and crease sets. Then UV & bake (Auto Seams, Bake to Low) and Export: GLB, FBX, OBJ, "
              "STL Print, USD Cage.",
         names=(("acabamento", "Stencils"), ("acabamento", "Pattern Fill"), ("acabamento", "Surface Grip"),
                ("acabamento", "Panel Line"), ("acabamento", "Sharpen"), ("acabamento", "Variable Bevel"), ("acabamento", "Vertex Bevel"),
                ("acabamento", "To Fillet"), ("acabamento", "To Chamfer"), ("acabamento", "Support Loops"),
                ("acabamento", "Auto Seams"), ("acabamento", "Bake to Low"), ("acabamento", "GLB"),
                ("acabamento", "OBJ"), ("acabamento", "STL Print"), ("acabamento", "USD Cage")),
         keys=()),
    "retopo": dict(title="Retopo: clean quads over a sculpt or scan",
         body="Follow the strip on top: select the sculpt, Make Live, then Quad Draw. Click dots; Shift+click fills "
              "a quad; Shift+drag relaxes; Ctrl+click adds a loop; F patches a hole; Esc when done. Automatic: "
              "Auto Quads, Smart Retopo, Clean to Quads. Check Mesh and Topo Guide grade the result; Rig-ready "
              "keeps vertex order.",
         names=(("retopo", "Make Live"), ("retopo", "Quad Draw"), ("retopo", "Auto Quads"),
                ("retopo", "Smart Retopo"), ("retopo", "Clean to Quads"), ("retopo", "Check Mesh"),
                ("retopo", "Topo Guide")),
         keys=(("Shift+LMB", "quad"), ("Shift+drag", "relax"), ("F", "patch"))),
    "medida": dict(title="Measure: work at real size",
         body="The Real scale strip sets 1 unit to m, cm or mm (none: Mako's classic sizes). Ruler measures "
              "distances and angles anywhere. Exact Size scales a part to the size you type; bevels keep their look. "
              "Human Scale shows a 1.75 m person at the 3D cursor. Scale Check finds unapplied scale, odd sizes and "
              "bevels bigger than the part.",
         names=(("medida", "Ruler"), ("medida", "Exact Size"), ("medida", "Human Scale"), ("medida", "Scale Check")),
         keys=()),
    "espalhar": dict(title="Scatter: rocks, grass, bolts on a surface",
         body="Spread copies over the part. Fill covers it all (in Edit Mode: the selected faces); Paint and "
              "Erase brush them on and off; Along Edges, On Points and Face Centers line them up, like bolts on "
              "a panel. Looks: Rocks, Grass, Debris, Bolts. Use Selected or Mix picks what to spread; Rules sets "
              "slope, edge fade and clumps. Each scatter is a History step; Realize makes real objects.",
         names=(("espalhar", "Fill"), ("espalhar", "Paint"), ("espalhar", "Erase"), ("espalhar", "Along Edges"),
                ("espalhar", "On Points"), ("espalhar", "Face Centers"), ("espalhar", "Rocks"),
                ("espalhar", "Grass"), ("espalhar", "Debris"), ("espalhar", "Bolts"), ("espalhar", "Realize")),
         keys=()),
    "alinhar": dict(title="Align: line up, center, stack",
         body="Select the parts, the target last, then X Min, X Mid, X Max (and Y, Z). Stack, Match Rotation, "
              "Face to Face. World: Center X, Y, Z, To World Origin, Drop to Floor. Along X spaces 3+ parts "
              "evenly. Place: Attach puts a part on a surface. In Edit Mode the tiles line points up.",
         names=(("alinhar", "X Min"), ("alinhar", "X Mid"), ("alinhar", "X Max"), ("alinhar", "Stack"),
                ("alinhar", "Match Rotation"), ("alinhar", "Face to Face"), ("alinhar", "Center X"),
                ("alinhar", "To World Origin"), ("alinhar", "Drop to Floor"), ("alinhar", "Along X"),
                ("alinhar", "Attach")),
         keys=(("F9", "change it afterwards"),)),
    "editar": dict(title="Edit: modeling in Edit Mode",
         body="Press Tab (or Edit Mesh) and this tab fills with Edit Mode tools: Extrude, Inset, Bevel, Bridge, "
              "Multi-Cut, Quick Loops, Grid Fill, Circularize, Target Weld, edge marks and symmetry. Each edit is a "
              "History step you can change later. In Object Mode it keeps the tools that work there, like Smart "
              "Inset and Auto Mirror.",
         names=(("editar", "Edit Mesh"), ("editar", "Extrude"), ("editar", "Inset"), ("editar", "Bevel"),
                ("editar", "Bridge"), ("editar", "Multi-Cut"), ("editar", "Quick Loops"), ("editar", "Grid Fill"),
                ("editar", "Circularize"), ("editar", "Target Weld"), ("editar", "Smart Inset"),
                ("editar", "Auto Mirror")),
         keys=(("Tab", "Edit Mode"),)),
    "deformar": dict(title="Deform: reshape a whole part",
         body="Shape a part without moving its points by hand. Bend, Taper, Twist and Stretch add a live deformer "
              "you can adjust. Lattice puts a cage around the part: move its points to deform. Conform presses parts "
              "or decals onto a surface. Radial Array repeats a part in a circle, like bolts around a wheel.",
         names=(("deformar", "Bend"), ("deformar", "Taper"), ("deformar", "Twist"), ("deformar", "Stretch"),
                ("deformar", "Lattice"), ("deformar", "Conform"), ("deformar", "Radial Array")),
         keys=()),
    "visual": dict(title="Display: help, view and themes",
         body="Help: Take the Tour, Shortcut Sheet, Edit Keys, Report a Bug, Contact Us, Updates. View: Viewport "
              "Look cycles clay, glossy and curvature; SubD Preview, Smart Menu, Maya Keys and Profiles. Studio "
              "light, Blender theme, and Reset Layout if the panel gets lost. Ctrl+wheel over the panel makes it "
              "darker.",
         names=(("visual", "Take the Tour"), ("visual", "Shortcut Sheet"), ("visual", "Edit Keys"),
                ("visual", "Report a Bug"), ("visual", "Contact Us"), ("visual", "Updates"),
                ("visual", "Viewport Look"), ("visual", "SubD Preview"), ("visual", "Smart Menu"),
                ("visual", "Maya Keys"), ("visual", "Profiles"), ("visual", "Reset Layout")),
         keys=(("Shift+Q", "Smart Menu"), ("Ctrl+wheel", "panel darkness"))),
    "biblioteca": dict(title="Library: materials and your kits",
         body="Materials: click Simple, Plastic, Metal or Glass for its swatches; hover one to preview it. Wear & "
              "Dirt adds edge wear and dirt in corners (Cycles). My Kits: Place drags a part over any surface; Save "
              "as Kit keeps the selected parts for every project. Right-click a kit to rename or delete it. Parts "
              "like bolts are in Create.",
         names=(("biblioteca", "Simple"), ("biblioteca", "Plastic"), ("biblioteca", "Metal"),
                ("biblioteca", "Glass"), ("biblioteca", "Wear & Dirt"), ("biblioteca", "Place"),
                ("biblioteca", "Save as Kit")),
         keys=()),
}
# ---------------------------------------------------------------------------
# flags
# ---------------------------------------------------------------------------

def should_show(store, version, prior=None):
    """'TOUR' on the first run, 'WHATS_NEW' when the version is newer than the last one seen, else None.
    prior: the version an older Mako left in its settings backup — someone who used Mako before this tour existed
    gets What's new (they know the panel), not the beginner tour."""
    if not store.get("tour_done"):
        if prior and U.vtuple(prior) < U.vtuple(version):
            return 'WHATS_NEW'
        return 'TOUR'
    seen = store.get("seen_version") or store.get("tour_done")
    if U.vtuple(version) > U.vtuple(seen):
        return 'WHATS_NEW'
    return None


def mark_tour_done(version=None):
    v = version or U.version()
    d = U.load()
    d["tour_done"] = v
    d["seen_version"] = v if U.vtuple(v) > U.vtuple(d.get("seen_version", "0")) else d.get("seen_version", v)
    U.save(d)


def mark_seen(version=None):
    """What's new was shown. Someone who got What's new instead of the tour knows the panel: the tour counts as
    done too (it stays one click away: Take the tour, or the palette)."""
    v = version or U.version()
    d = U.load()
    d["seen_version"] = v
    d.setdefault("tour_done", v)
    U.save(d)


def reset_flags():
    d = U.load()
    d.pop("tour_done", None)
    d.pop("seen_version", None)
    U.save(d)


# ---------------------------------------------------------------------------
# What's new: the newest section of CHANGELOG.md
# ---------------------------------------------------------------------------

def _changelog_path():
    here = os.path.dirname(__file__)
    for p in (os.path.join(here, "CHANGELOG.md"), os.path.join(os.path.dirname(here), "CHANGELOG.md")):
        if os.path.isfile(p):
            return p
    return None


def parse_changelog(text, version, n=5):
    """(title, [lines]) of '## <version>: title' — the top n bullets, each cut to its first sentence."""
    title, lines, inside = None, [], False
    for raw in text.splitlines():
        ln = raw.strip()
        if ln.startswith("## "):
            if inside:
                break
            head = ln[3:]
            v, _, t = head.partition(":")
            if v.strip() == version:
                inside, title = True, t.strip()
            continue
        if inside and ln.startswith("- "):
            item = ln[2:].strip()
            cut = item.find(". ")
            if 0 < cut < 150:
                item = item[:cut + 1]
            elif len(item) > 150:
                item = item[:147].rsplit(" ", 1)[0] + "…"
            lines.append(item)
            if len(lines) >= n:
                break
    return (title, lines) if title is not None else None


def whats_new(version=None, n=5):
    version = version or U.version()
    p = _changelog_path()
    if p:
        try:
            with open(p, encoding="utf-8") as f:
                got = parse_changelog(f.read(), version, n)
            if got:
                return got
        except OSError:
            pass
    if version in WHATS_NEW:
        t, lines = WHATS_NEW[version]
        return t, lines[:n]
    older = [v for v in WHATS_NEW if U.vtuple(v) <= U.vtuple(version)       # a fix release (0.69.1): the notes
             and U.vtuple(v)[:2] == U.vtuple(version)[:2]]                    # of its line (0.69.0)
    if older:
        t, lines = WHATS_NEW[max(older, key=U.vtuple)]
        return t, lines[:n]
    return ("Mako was updated", ["Your settings, favorites and kits were kept."])


# ---------------------------------------------------------------------------


# used when the changelog file isn't shipped next to the add-on
WHATS_NEW = {          # baked from CHANGELOG.md (not shipped): "Headline: one line" each, newest version first
    "0.98.1": ("A ring of cuts works", [
        "Fixed: Radial Array on a cutter, around the part it cuts, now makes every hole.",
        "In a file where the cuts went away: select the cutter and run Radial Array once more.",
    ]),
    "0.98.0": ("Creases you can soften", [
        "Mark Crease has a Softness: the held edge becomes a clean round, live, with no edges added to your mesh.",
        "Bevel goes past loops on flat faces; when a short edge does stop it, the balloon shows the size it got.",
        "Applying location, rotation or scale is a History step, and the steps before it stay editable.",
    ]),
    "0.97.0": ("Record a timelapse of your work", [
        "Record Timelapse, in Display: a picture after each action, with a camera that turns slowly around the part.",
        "Make Video turns them into an MP4 in the background, with tool names and a final turn.",
        "What you undo leaves the video. Your view and your file are not touched.",
    ]),
    "0.96.1": ("Every button shows what it does", [
        "Hold the mouse over any tool: 82 more of them now play a short animation of what it does.",
        "Fixed: Radial Array around a Lathe part always uses its axis.",
        "Fixed: Edge Kit on edges that meet puts one detail in the corner.",
    ]),
    "0.96.0": ("A skin of panels, rings and hinges", [
        "Plating: select faces and they become panels that follow their outline, with hatches, slots and bolts. One step in the History.",
        "Radial Array: click the object in the middle and the copies go around it. Hinge: doors and flaps with one Open value.",
        "Functional parts in Create: hinges, latches, pistons, wheels, seats, a console and more.",
        "Save as Stencil keeps your own drawings. Stencils go around (R) and mirrored (V), and a Damage family is new.",
        "Bake Final makes one clean, closed mesh of the selected parts.",
        "Fixed: Shift+D gives the copy its own cuts, and materials given after the cuts stay on their faces.",
    ]),
    "0.95.0": ("Face Grid bends with the part", [
        "On a cylinder, cone or ball the grid rolls around it with whole cells; on any other curve it lies on the surface around the mouse.",
        "What you draw is cut or raised along the curve, also over the place where it closes, and all the way round.",
        "R repeats it around the part, the arrow keys change how many.",
        "New to draw with: triangle, diamond, pentagon, hexagon and octagon. P changes the shape.",
        "New values of a Grid Cut: Contact rounds where it meets the part; Taper, Twist and Tilt shape its far end.",
        "Fixed: after a tool ended with an error, new cuts could stay out of the History.",
    ]),
    "0.94.0": ("Parts with many cuts are much lighter", [
        "Moving or turning a part no longer makes its cuts again: it is instant, however many there are.",
        "Stencils that do not touch each other are cut in one go: editing a full part takes about a third of the time.",
        "Nothing to switch on. It settles by itself when you stop for a moment, and every cut stays editable.",
    ]),
    "0.93.1": ("Cuts that touch no longer erase the part", [
        "A cut that fails is made again with a safer method by itself: parts and sheets stay whole.",
        "Flat caps with a rounded rim get the full grid and the round one.",
        "Raised stencils stand on the part, with nothing left floating.",
        "Delete History is much faster on parts with many cuts.",
    ]),
    "0.93.0": ("Round grid, and panel lines cut while you draw", [
        "Face Grid: R turns the grid round, with slices and rings. What you draw comes round the middle: holes, squares, teeth.",
        "The arrow keys change how many; Around does the same in the History.",
        "Panel Line, Rivet Line and Hatch are cut while you draw, with small soft corners and round ends.",
        "Lines run over hard edges, Seam Line is a hairline between two plates, and the balloon sets corners and edges.",
        "Drag a point to move it, click on the line to put one in, right click takes it out. Edit Line Points opens a line again.",
    ]),
    "0.92.1": ("Delete History bakes everything you see", [
        "Delete History and Bake up to Here put cuts, stencils and modifiers into the mesh. Before, the cuts came back.",
        "Face Grid: I turns a drawing in or out.",
        "Face Grid: round walls shade clean where edges of the part run under them.",
        "The panel no longer blinks when you confirm a balloon.",
    ]),
    "0.92.0": ("Face Grid: draw on the face, push it in or pull it out", [
        "A grid lies on the face under the mouse, turned the way the face runs, with whole cells from edge to edge.",
        "Draw with cells, lines and circles. Drag a corner to round it; C cuts or rounds the corners you point at.",
        "Blue is solid, red is a hole in it: X changes the colour.",
        "Grab the drawing and push it in or pull it out; past the back it is a hole. Type a number for an exact depth.",
        "Every drawing is a step of the History, and Edit Grid Drawing opens it again.",
    ]),
    "0.91.1": ("Stencil values checked one by one", [
        "Edge works on Markings too; Hole Size only shows where it does something.",
        "Changing the Tone no longer rebuilds the cut.",
    ]),
    "0.91.0": ("Stencils: one window, sunk, raised or a hole", [
        "Stencils: click a picture, then click on the part. Detail Stamp and the library are one tool.",
        "Sunk, Raised or Hole for every shape, and a Round, Flat or Sharp edge. Press I to invert while placing.",
        "Clean floors and rims on sheets without thickness; Depth sets how thick the rim of a hole is.",
        "Pattern Fill shows every pattern by picture. Sliders in the History answer while you drag.",
        "Panel Line, Rivet Line and Hatch rebuilt: light, clean and evenly spaced.",
    ]),
    "0.90.0": ("Stencils that follow the mouse", [
        "Detail Stamp moves a light version of the stencil; it turns into the final one when the mouse rests or you click.",
        "The speed no longer depends on how many stencils the part already has.",
        "Stencils have about half the faces, with the same smooth look.",
    ]),
    "0.89.0": ("Stencils: 212 details for hard surface", [
        "Stencil Library: triangles, panels, symbols, screws, pipes, connectors, pistons, vents and wear, with pictures.",
        "Detail Stamp cuts live under the mouse: hold S for the depth, hold B for the bevel. Flat, cylinder or sphere.",
        "Cuts and stencils are History steps: change depth, bevel, size and tone, turn them off, move or delete them.",
        "Round Cut: round the edges a cut left, as much or as little as you want.",
        "Light, Mid and Dark Tone: three neutral paints, for the part or only for the inside of a stencil.",
        "New: Bevel corner styles, Edge Kit along edges, Auto Panels on a face, and Creases in Hard S.",
    ]),
    "0.88.0": ("Hard S: a home for hard-surface detail", [
        "Hard S replaces Finish, right after Edit: the same tools, plus everything for detail.",
        "Detail Stamp: point at the part and click to place a vent, screw, hatch or triangle exactly there, live.",
        "Pattern Fill: 87 shapes with pictures, sized to the face, with sharp, chamfered or round edges.",
        "Surface Grip: 20 fine surfaces (knurling, weaves, brushed metal, panel lines) as a material, with no geometry.",
        "Live cuts now show in Edit Mode, so what you model no longer disappears under a cut when you leave it.",
        "Smart Inset: straight or round corners (R), and Keep Shape stops before a narrow part closes.",
    ]),
    "0.87.0": ("Hard-surface edits stay put", [
        "'Live for All Tools' is now off by default: a Make Live surface no longer pulls your extrudes and cuts onto it, so hard-surface geometry stays where you put it. Turn it on in Edit when you want the retopo sticking.",
    ]),
    "0.86.0": ("Pattern Fill — holes and details in one click", [
        "Pattern Fill (Cuts): select a face and fill it with a pattern — dots, hex, honeycomb, squares or slots — as holes, recesses or relief. It's a live cut you can edit, and it adds geometry only in that face, no loops across the model.",
    ]),
    "0.85.0": ("Finer bevels, cleaner cuts", [
        "Bevel: dragging to set a bevel's width now feels the same on any part size — fine control for small bevels, even on a small feature of a big object after many edits.",
        "Apply Cuts: a new 'Clean up topology' option, on by default, merges the coplanar splits a boolean leaves so the applied mesh is tidy — design-first, no manual cleanup.",
    ]),
    "0.84.0": ("A cleaner Vent, and honest Fire & Smoke", [
        "Vent: the Vent primitive now builds with no duplicate vertices — a clean mesh with the same shape.",
        "Fire & Smoke: these Simulation tiles now sit behind a preference, off by default; turn 'Fire & Smoke' on in the add-on preferences once your Blender bakes fluid simulation correctly.",
    ]),
    "0.83.1": ("A dock preview that sits still", [
        "Docking: the blue preview outline now hugs the panel exactly and no longer drifts or overhangs while you drag near an edge.",
    ]),
    "0.83.0": ("Bake to Quads, lighter blends, a tighter dock", [
        "SDF Blend: new blends start light and update in a fraction of a second; lower Voxel Size for finer detail.",
        "Bake to Quads: turn an SDF blend into clean all-quad topology that keeps the form.",
        "Docking: the blue preview outline now hugs the panel exactly on both edges, at any height.",
    ]),
    "0.82.0": ("Shapes you can change, a smarter ring", [
        "Create: every drawn shape has F9 and stays editable in the History; Edit Shape moves or adds points.",
        "Freehand: Shift adds a stroke, Ctrl subtracts it; Line, Polygon and Arc snap to close.",
        "Right-click ring: in Edit Mode a row of next-step tools for the selection; smooth, not jagged.",
        "SDF Blend: light preview while you move, full quality when you let go.",
        "Edge Cutter: no near-duplicate points; Smart Inset and History faster; Extras and Finalize left Create.",
    ]),
    "0.81.3": ("Fixes", [
        "Update: Update Now on the card installs right away, no second question.",
        "Clear Fillet gives the corner its shading back; Sweep works with a bevelled profile curve.",
        "Emboss Logo without a click goes on the face toward you; Weld Square has crisp corners.",
    ]),
    "0.81.2": ("Fixes", [
        "Scatter: follows the vertex group as you paint it now; Paint: Esc undoes the session, a click paints.",
        "Tooltips: clips for Emboss Logo, Clear Fillet, Sweep My Profile; closer clips for Sharpen, Weld and more.",
        "Panel: long one-word names break with a hyphen (Circu-larize) instead of being cut.",
        "Panel: turning the add-on off and on no longer leaves sidebar panels empty.",
    ]),
    "0.81.1": ("Small touches", [
        "Updates: Mako looks for a new version every hour while Blender is open and tells you when it finds one.",
        "Docking: drop the panel at any height on the left or right edge; the blue preview follows you down.",
        "Header: a click on the fin or the wordmark opens About; a drag there moves the panel.",
        "What's new: the MAKO Mesh fin and wordmark on top, with the version.",
    ]),
    "0.81.0": ("Scatter, Align and a History you can share", [
        "Tabs: Create, Edit, Curves, Cuts, Finish, Retopo / Measure, Scatter, Deform, Display, Library, Align.",
        "Scatter: fill, paint or line up rocks, grass, debris or bolts; every scatter is a History step.",
        "Align: X, Y, Z Min, Mid, Max on the active part, center on the world, stack, distribute, place.",
        "History: copy and paste steps, share a step between parts, save recipes, play the part's timeline.",
        "History: going back to a value you had, or turning a step back on, is instant now.",
        "Tooltips: 237 tools show a short clip of the real tool, and every tool explains what it does.",
    ]),
    "0.80.0": ("A tour of every tab", [
        "Tour: 20 cards: the header, the Pivot card, favorites and sets, one card per tab, History, Search, Help.",
        "Tour: every picture is drawn by the panel itself, so it always matches what you see.",
    ]),
    "0.79.1": ("Tabs in colour, lined up", [
        "Tabs: every tab shows its colour; the second row sits on the first row's columns.",
        "Folded panel: its tab shows the same MAKO fin as the header.",
    ]),
    "0.79.0": ("A Library that fits", [
        "Library: the same tile grid as every tab: material families open small swatches, preview on hover.",
        "My Kits: Save as Kit, your kits with thumbnails, right-click to rename, delete or open the folder.",
        "Parts live in Create now: right-click Bolt, Nut or Rivet for size M3-M16, head and shaft.",
    ]),
    "0.78.0": ("Snap, favorite sets, four fixes", [
        "Snap: a split button in the Pivot card: the magnet toggles snapping, the other half picks targets.",
        "Favorites: 8 fixed slots; a missing tool keeps its place as a ghost, so the other keys don't move.",
        "Favorite sets: name, switch, import and export your 1-8; a set can load by itself in Edit Mode.",
        "Fixes: Edge Cutter closes the part, Bridge is a History step, Face to Face works in Object Mode.",
        "Mirror by ID accepts loose symmetric islands; Smart Retopo no longer shows a false warning.",
    ]),
    "0.77.1": ("Updates without a restart", [
        "Update: a Mako tool left open is closed cleanly, and its overlay, cursor and header go away.",
        "Update: old timers stop, the panel stays clickable, and your settings backup is saved first.",
        "Update: a refused zip shows an error instead of Installed; the updated card shows once, also via Blender.",
    ]),
    "0.77.0": ("A History you can trust", [
        "History: Round Hole, Extrude and Boolean Cleanup rebuild the same every time; bevels keep all their edges.",
        "Support Loops: no more collapsed loops, stray points or zero-area faces at tight corners.",
        "Edit Mode: changing a step keeps your own selection; a step that broke says failed, with the reason.",
        "Clear Sharp: hovering it no longer removes Sharpen's modifiers; Unlock keeps the picked step.",
    ]),
    "0.76.0": ("Every tab one click away", [
        "Tabs: two rows, no More: Origin, Edit, Deform, Display and Library sit under the first six.",
        "Header: the wordmark reads MAKO Mesh, the first tool of the Mako Suite.",
        "Measure: Photo References left the panel; Measure is real size, ruler and scale check.",
    ]),
    "0.75.0": ("Less to learn, more to use", [
        "Focus: Suzanne and the Model Sheet left the panel; the ' keys are Blender's again.",
        "Cable: draws in empty space too (on the ground or at the 3D cursor's depth), no error.",
        "Mirror: keeps the side your part is on; Origin Top/Base follow the world.",
        "Blend Union: a round fillet where parts meet; Boolean fixes for touching and self-overlapping cutters.",
        "Panel: drawer focus mode, smooth fold, blue dock preview, soft shadow, key numbers always visible.",
    ]),
    "0.72.0": ("A panel you can read at a glance", [
        "Tabs in job order: Create, Curves, Cuts, Finish, Retopo, Measure; labelled families; Extras hidden.",
        "Quad Draw: Shift fills the right quad under the cursor, never overlapping; Shift+Wheel tries the next one.",
        "Hard-surface: Smart Menu (Shift+Q), Repeat Cut, Bevel Width, Strip Width, Draw Cutter Make/Intersect.",
        "History: right-click menu, Bake up to Here, deterministic rebuilds, faster drags, safe Delete History.",
        "Retopo: Quad Cage after Sharpen grades A, Auto Quads on open meshes, tighter UVs; Contact Us in About.",
    ]),
    "0.71.0": ("Cleaner quads, Maya-friendly keys", [
        "Quad Cage: field-aligned layout with half the poles; Keep topology cleans light meshes.",
        "Auto Quads: guide strokes steer the flow; non-closed meshes are repaired or the reason is shown.",
        "Smart Inset: Alt keeps navigation, outset is O, type values, Ctrl+Z cancels; inner vertices follow the rim.",
        "Edit Mode: Create tiles add into the mesh you're editing; Maya keys: E rotates, Ctrl+E extrudes.",
        "Quad Draw: smooth hover on 2M-triangle meshes; Export runs Studio QC first with Export Anyway.",
    ]),
    "0.70.0": ("Every overlay closes like it should", [
        "N key: Blender's sidebar again; turn the panel on N back on in Preferences.",
        "One layer at a time: a drawer, card or menu closes on a click anywhere outside it, in any view, or Esc.",
        "Keys: 1–8 follow one rule over the panel and the view; Edit Mode 1/2/3 stay vertex / edge / face.",
        "Small views: the panel folds its chrome so the tools always keep a row; overlays fit at 2x.",
        "Sheet editor: Ctrl+Z inside, right click cancels only the drag, Auto keeps your boxes.",
        "Settings kept: tone, darkness, place and Pivot bar survive File › New and a restart.",
    ]),
    "0.69.0": ("Hard-surface pack", [
        "Draw Cutter: draw box, circle, polygon or lasso cutters on the surface, with a live result.",
        "Sharpen: one click sets sharp edges, bevel weights, Bevel, Weld and Weighted Normal.",
        "To Fillet / To Chamfer / Unchamfer: convert bevel strips or remove them back to a sharp corner.",
        "Boolean Cleanup: welds seams, removes slivers, dissolves coplanar splits and fixes normals.",
    ]),
    "0.68.0": ("Panel polish", [
        "Contrast: text at least 4.5:1 on Black, Graphite and Abyss; 10 px minimum.",
        "Tip line: hover a tool for its name, what it does and its key.",
        "History: drag a step to reorder it; Delete History asks twice.",
        "About: the wordmark opens What's new, Shortcut sheet, Tour, Profiles and updates.",
        "Ghost preview: hover a History step to see the part at that step.",
    ]),
    "0.67.0": ("Retopo in one click", [
        "Smart Inset Spread: dense round corners inset with no merges or crossings.",
        "Auto Quads: one-click quad retopology with guides, symmetry and density.",
        "Patch Patterns: grid or 1/2/3-pole fills; the wheel cycles them.",
        "Bake from Live: normal and AO maps onto the retopo, UVs made if missing.",
        "Autosave: recovery copies every 3 minutes without touching your file.",
    ]),
    "0.66.0": ("From boolean to SubD cage", [
        "Quad Cage: a boolean result becomes an all-quad, manifold SubD cage.",
        "Clean to Quads: a light in-place cleanup, optional all-quads split.",
        "Topology Guide: grades the mesh A–F and marks problems with short tips.",
    ]),
    "0.65.1": ("Find anything, learn everything", [
        "Command palette: Alt+Space searches every tool; Ctrl+1–8 makes a favorite.",
        "Shortcut sheet: hold ? or F1 for the keys of your mode; tap to pin.",
        "Profiles: Hard-surface, Retopo and Sheet layouts; share yours as JSON.",
        "Tour and What's new: four short cards, and this card after each update.",
    ]),
    "0.65.0": ("Find anything, learn everything", [
        "Command palette: Alt+Space over the 3D view searches every tool; Ctrl+1–8 makes the highlighted one a "
        "favorite.",
        "Hold ? (or F1) for every Mako shortcut on one sheet, with the keys of your mode highlighted.",
        "Workspace profiles: Hard-surface, Retopo, Sheet, or your own; export them for your team.",
        "History preview: hover a step to see the part as it was right after it.",
    ]),
    "0.64.1": ("Favorite keys everywhere; a darker panel on demand", [
        "Keys 1–8 run your favorites anywhere over a 3D view, not only over the panel.",
        "In Edit Mode, 1/2/3 stay vertex / edge / face; 4–8 run favorites (an option gives 1/2/3 to favorites).",
        "Darker panel: a new Abyss tone and a Darkness slider (Display), or Ctrl+wheel over the panel.",
    ]),
    "0.64.0": ("Model Sheet Rig, Smart Inset, multi-viewport fixes", [
        "Mako Sheet Rig: one model sheet, views found and split, each on its own axis plane.",
        "Smart Inset never folds over itself: short edges merge, crowded vertices stop before crossing.",
        "Edge bars and floating windows behave with split viewports and second windows.",
        "Clean + Bevel repairs broken boolean results; Instant Cut handles self-crossing strokes.",
    ]),
}



# ---------------------------------------------------------------------------
# drawing
# ---------------------------------------------------------------------------

CARD_W = 520
ILLU_H = 278            # every tour card keeps this picture height (two tab rows + two tile rows of the panel), so
ILLU_NEW = 96           # Next / Back never move while you page through. What's new: a smaller picture
LEGEND_GAP = 16
BODY_LINES = 6          # a card's words: at most this many lines (tests/test_gx_tour.py checks none is cut)

_st = {"on": False, "region": None, "mode": 'TOUR', "i": 0, "hits": {}, "hover": None, "t0": 0.0}
_handle = [None]
_errors = []            # (card, error) of a picture that failed: the card still shows its words (tests: empty)
_missing = set()        # glyph names a picture asked for that vicons doesn't have (tests: must stay empty)
_wrap_cache = {}


def A2():
    return U.A2


def tab_name(sec):
    return A2().CAT_NAME.get(sec, sec)


class _Area:
    """The pictures' own 'viewport' for the panel's drawing code: no drawer open, no flags, nothing hovered."""
    type = 'VIEW_3D'

    def as_pointer(self):
        return -7402026


_AREA = _Area()


def _hits(s):
    return U.P().Ctx(s, None, None)          # no mouse: nothing lights up, no tooltips


@contextmanager
def _as_panel():
    """The panel's palette (Black / Graphite / Abyss + Darkness) and full-size tab rows while a picture draws."""
    a2 = A2()
    cur, names = set(a2._CUR), a2._TAB_NAMES_ALL
    a2._CUR.clear()
    try:
        with a2.graphite():
            yield
    finally:
        a2._CUR.clear()
        a2._CUR.update(cur)
        a2._TAB_NAMES_ALL = names


def _ico(name, cx, cy, size, c):
    ok = A2()._icon(name, cx, cy, size, c)
    if not ok:
        _missing.add(name)
    return ok


def _shell(x, y, w, h, s):
    """The panel's body, as panel_a2._draw lays it: shadow, edge, gradient, relief, the top highlight."""
    a2, p = A2(), U.P()
    r = U.S(U.R_XL, s)
    a2.elevation(x, y, w, h, r, s, 1.0, 0.8)
    p.rr(x, y, w, h, r, a2.col("border"))
    a2._rr_grad(x + 1, y + 1, w - 2, h - 2, r - 1, a2.col("panel_top", 0.985), a2.col("panel", 0.985))
    a2.relief(x, y, w, h, r, s)
    p.rr(x + r, y + h - 2, w - 2 * r, 1, 0, (1, 1, 1, 0.05))


def _dim(x, y, w, h, s, r=None):
    """The panel's focus look (an open drawer dims the rest): what the card isn't about steps back."""
    U.P().rr(int(x), int(y), int(w), int(h), U.S(U.R_LG, s) if r is None else r, A2().col("panel", 0.62))


def _pw(s):
    return U.S(A2().W, s)


def _iw(s):
    return _pw(s) - 2 * U.S(A2().M, s)


# ----- the panel's blocks, drawn by the panel's code -----------------------------------------------------------

HEAD_PARTS = ("fin", "wordmark", "search", "update", "settings", "dock", "collapse")


def _head(x, top, w, s):
    """The header row (panel_a2._draw_head without its clicks, tooltips and update announcements). Returns the
    centre of each part (HEAD_PARTS)."""
    a2, p = A2(), U.P()
    hb = U.S(a2.HEAD, s)
    by = top - U.S(a2.HEAD_TOP, s) - hb
    x0 = x + U.S(a2.M, s)
    lg = U.S(20, s)
    a2._draw_logo(x0 + (hb - lg) // 2, by + (hb - lg) // 2, lg, False)
    out = {"fin": (x0 + hb / 2, by + hb / 2)}
    fs = U.S(U.FS_MD, s)
    wx = x0 + hb + U.S(4, s)
    bl_ = a2.base(by, hb, fs)
    sp_ = U.S(1.5, s) or 1
    wm = sum(p.tw(ch, fs, bold=True) for ch in a2.WORDMARK) + sp_ * (len(a2.WORDMARK) - 1)
    p.text(wx, bl_, a2.WORDMARK, fs, a2.col("txt"), bold=True, spacing=sp_)
    p.text(wx + int(wm + 0.999) + U.S(4, s), bl_, a2.WORDMARK_SUB, fs, a2.col("label"))
    out["wordmark"] = (wx + wm / 2, by + hb / 2)
    bw, gap = hb, U.S(4, s)
    bx = x + w - U.S(a2.M, s) - bw
    c = _hits(s)
    for key in ("collapse", "dock", "settings", "update", "search"):
        cc = a2.col("label")
        if key == "collapse":
            a2._chevrons(bx + bw / 2, by + bw / 2, 3 * s, cc, 1, s)
        elif key == "update":
            a2._draw_update_btn(c, bx, by, bw, False, s)
        else:                                    # docked by default (top right): its button offers Float
            _ico({"dock": "Float", "settings": "Settings", "search": "Search"}[key], bx + bw / 2, by + bw / 2,
                 U.S(a2.ICON_SM, s), cc)
        out[key] = (bx + bw / 2, by + bw / 2)
        bx -= bw + gap
    return out


def _head_h(s):
    a2 = A2()
    return U.S(a2.HEAD_TOP, s) + U.S(a2.HEAD, s)


def mini_tabs(context, c, x, top, w, s, active=None):
    """Both tab rows (panel_a2._draw_tabs) with `active` picked: the tabs' own glyphs, colours and names."""
    a2, p = A2(), U.P()
    th = a2._tab_h(s)
    ty, ty2 = top - th, top - 2 * th
    cells, cells2 = a2._tab_cells(x, w), a2._tab_cells2(x, w)
    p.rr(x, ty2, w, 1, 0, a2.col("border"))
    a2._TAB_NAMES_ALL = a2._tab_names_fit(min(cells[0][1], cells2[0][1]), s)
    on = None
    for row, cl, yy in ((a2.CATS, cells, ty), (a2.CATS2, cells2, ty2)):
        for i, (cat, sec, name) in enumerate(row):
            if i >= len(cl):
                break
            tx, tw_ = cl[i]
            if a2._tab(context, c, cat, sec, name, tx, yy, tw_, sec == active, s):
                on = (tx, tw_, yy)
    if on:                                       # the picked tab's 2 px underline (the panel's, without its glide)
        ins = U.S(6, s)
        p.rr(on[0] + ins, on[2], on[1] - 2 * ins, U.S(2, s), 1, a2.hx(a2.BRAND))
    return 2 * th


def tab_grid(context, sec):
    """What the panel's tool area shows for one tab: panel_a2._grid_model with only `sec` open, not expanded
    (two rows, its strip, +N). dict(tiles, core, placed, more, strip, units, every)."""
    a2 = A2()
    every = a2._tiles(context, [sec])
    core = [r for r in every if not a2.is_extra(r)]
    tiles = [r for _k, r in sorted(((a2.pin_rank(r), i), r) for i, r in enumerate(core))]
    items = a2._items(tiles)
    units = a2._unit_tiles(context, [sec])
    strip = "units" if units and sec == "medida" else ("steps" if sec == "retopo" and a2.steps_on() else None)
    max_rows = 1 if strip else 2
    plain = a2._flow(items)
    more = None
    if ((plain[-1][2] + 1) if plain else 0) > max_rows:
        placed = a2._flow(items, max_rows, reserve_last=True)
        hidden = len(core) - sum(a2._tools_in(it) for it, _c, _r in placed)
        more = (a2.COLS - 1, max_rows - 1, f"+{hidden}", "More")
    else:
        placed = plain
    return dict(tiles=tiles, core=core, placed=placed, more=more, strip=strip, units=units, every=every)


def families(sec):
    """A tab's labelled families, in the panel's order (newtools.LAYOUT; the Library: its two groups)."""
    a2 = A2()
    NT = a2._cat()
    fams = [f for f, _k in (getattr(NT, "LAYOUT", {}) if NT else {}).get(sec, [])]
    if not fams and sec == a2.LIB_SEC:
        fams = ["Materials", "My Kits"]
    return fams


def mini_grid(context, c, sec, x, top, w, s):
    """The tool area of one tab as the panel draws it (strip, two rows of tiles, +N) and its tip line."""
    a2, p = A2(), U.P()
    gm = tab_grid(context, sec)
    cols = a2._cols(x, w)
    th, rg = U.S(a2.TILE_H, s), U.S(a2.ROW_GAP, s)
    if gm["strip"] == "steps":
        a2._draw_steps(context, c, x, top, w, s)
    elif gm["strip"] == "units":
        a2._units_strip(context, c, "medida", gm["units"], x, top, w, s)
    gy = top - (U.S(a2.STEPS_H + 8, s) if gm["strip"] else 0)

    def cell_y(row):
        return gy - (row + 1) * th - row * rg

    rooms = a2._label_rooms(gm["placed"], cols, s)
    for it, ci, row in gm["placed"]:
        ty, tx = cell_y(row), cols[ci][0]
        if it[0] == "units":
            tw_ = cols[ci + it[4] - 1][0] + cols[ci + it[4] - 1][1] - tx
            a2._units_tile(context, c, it[1], it[2], it[3], tx, ty, tw_, s)
        else:
            a2._tile(context, c, it[1], it[2], it[3], tx, ty, cols[ci][1], s, it[3], rooms.get((row, ci)))
    if gm["more"] is not None:
        ci, row, big, small = gm["more"]
        a2._more_tile(c, cols[ci][0], cell_y(row), cols[ci][1], big, small, len(gm["core"]), _AREA, s)
    area_h = U.S(a2.FIXED_H, s)
    if not gm["tiles"]:
        a2._empty_state(context, c, x, top - area_h, w, area_h, [sec], s)
    nh, fs = U.S(a2.NOTE_H, s), U.S(U.FS_SM, s)          # the tip line, nothing hovered: what the tab is for
    ny = top - area_h - U.S(4, s) - nh
    bl_ = a2.base(ny, nh, fs)
    line = a2.tab_purpose(sec)
    rows_ = max([r for _i, _c, r in gm["placed"]] + ([gm["more"][1]] if gm["more"] else []) + [-1]) + 1
    spare = area_h - (U.S(a2.STEPS_H + 8, s) if gm["strip"] else 0) - a2._rows_h(rows_, {}, s)
    if p.tw(line, fs) > w - U.S(8, s) and spare >= U.S(a2.LINE_H, s):   # room above (one row): it wraps, as there
        lines = p.wrap(line, fs, w - U.S(8, s), 2)
        for i, ln in enumerate(lines):
            p.text(x + U.S(4, s), bl_ + (len(lines) - 1 - i) * U.S(a2.LINE_H + 1, s), ln, fs, a2.col("muted"))
    else:
        sp = a2._fit_spacing(line, fs, w - U.S(8, s), s * 0.5)
        line = line if sp is not None else a2._cut(line, fs, w - U.S(8, s))
        p.text_condensed(x + U.S(4, s), bl_, line, fs, a2.col("muted"), spacing=sp or 0.0)
    return area_h + U.S(4, s) + nh


def _grid_h(s):
    a2 = A2()
    return U.S(a2.FIXED_H, s) + U.S(4, s) + U.S(a2.NOTE_H, s)


def example_favs(context=None):
    """The built-in Hard-surface favorite set as favorite entries (None where a tool is missing)."""
    from . import favsets as FS, library as L
    by = {e[0]: e for e in L._reg()}
    out = [L._entry_of(it, by) for it in L.norm_slots(list(FS.BUILTIN["Hard-surface"]))]
    return (out + [None] * 8)[:8]


def _fav_pill(x_right, top, label, s, open_=False):
    """The favorite-set pill (panel_a2._fav_set_pill as it shows while the row is hovered, or its drawer open)."""
    a2, p = A2(), U.P()
    fs, ph = U.S(U.FS_XS, s), U.S(14, s)
    wd = int(p.tw(label, fs) + 0.999) + U.S(22, s)
    px, py = int(x_right - wd), int(top - U.S(2, s))
    if open_:
        a2._sel_card(px, py, wd, ph, ph // 2, a2.col("inset"))
    else:
        a2._card(px, py, wd, ph, ph // 2, a2.col("inset"), a2.col("border"))
    tx = px + U.S(8, s)
    p.text(tx, a2.base(py, ph, fs), label, fs, a2.col("txt") if open_ else a2.col("label"))
    ex = tx + int(p.tw(label, fs) + 0.999)
    k = U.S(2, s) + 0.5
    ccx, ccy = ex + U.S(7, s), py + ph / 2
    p._aa_line([(ccx - k, ccy + k / 2), (ccx, ccy - k / 2), (ccx + k, ccy + k / 2)], a2.col("muted"), 1.1 * s,
               closed=False)


def mini_favs(context, x, top, w, s, favs):
    """The favorites row (panel_a2._draw_favs with the row hovered): 8 slots, each tool's grid glyph in its tab's
    colour, its key in the corner; an empty slot is a dashed +."""
    a2, p = A2(), U.P()
    from . import library as L
    fh = U.S(a2.FAV, s)
    fy = top - fh
    r = U.S(U.R_MD, s)
    for i, (fx, t) in enumerate(a2.split(x, w, 8, U.S(4, s))):
        e = favs[i] if i < len(favs) else None
        if e is not None and not L.is_ghost(e):
            a2._btn(fx, fy, t, fh, r, False, s=s)
            name = a2._fav_glyph(e, context)
            if not (name and _ico(name, fx + t / 2, fy + fh / 2, U.S(a2.ICON, s), a2.hx(a2.fav_hex(e[2])))):
                p.text(fx + t // 2, a2.base(fy, fh, U.S(U.FS_XS, s)), e[1].split()[-1][:4], U.S(U.FS_XS, s),
                       a2.col("txt"), 'C', bold=True)
        else:
            a2._dashed(fx + 0.5, fy + 0.5, t - 1, fh - 1, r, a2.col("more_line"), s)
            fs = U.S(U.FS_LG, s)
            p.text(fx + t // 2, a2.base(fy, fh, fs), "+", fs, a2.col("muted"), 'C')
        p.text(fx + t - U.S(3, s), fy + U.S(3, s), str(i + 1), U.S(U.FS_XS, s), a2.col("label"), 'R')
    return fh


# ----- the words beside a picture -----------------------------------------------------------------------------

def _legend(rows, x, top, w, s, pitch=30):
    """rows: (glyph name | callable(cx, cy, size) | None, title, job): title bold, job muted under it."""
    a2, p = A2(), U.P()
    fs = U.S(U.FS_SM, s)
    gsz = U.S(16, s)
    y = top
    for g, title, job in rows:
        y -= U.S(pitch, s)
        cx, cy = x + gsz / 2, y + U.S(pitch, s) - U.S(9, s)
        if callable(g):
            g(cx, cy, gsz)
        elif g:
            _ico(g, cx, cy, gsz, a2.col("label"))
        tx = x + (gsz + U.S(8, s) if g else 0)
        room = x + w - tx
        p.text(tx, y + U.S(pitch, s) - U.S(13, s), a2._cut(title, fs, room, bold=True), fs, a2.col("txt"), bold=True)
        if job:
            p.text(tx, y + U.S(pitch, s) - U.S(26, s), a2._cut(job, fs, room), fs, a2.col("muted"))
    return top - y


def _bullets(lines, x, top, w, s, color=None):
    """Short lines, each with a 5 px dot (the What's new card's style); a long one wraps to 2 lines."""
    a2, p = A2(), U.P()
    fs = U.S(U.FS_SM, s)
    y = top
    for ln in lines:
        for j, part in enumerate(p.wrap(ln, fs, w - U.S(12, s), 2)):
            y -= U.S(15, s)
            if j == 0:
                p.rr(x, y + U.S(4, s), U.S(5, s), U.S(5, s), U.S(3, s), color or a2.hx(a2.BRAND))
            p.text(x + U.S(12, s), y + U.S(2, s), part, fs, a2.col("label"))
        y -= U.S(6, s)
    return top - y


# ----- the pictures --------------------------------------------------------------------------------------------

def _pic_intro(context, x, y, w, h, s):
    a2, p = A2(), U.P()
    pw = _pw(s)
    cx = x + w / 2
    lg = U.S(36, s)
    fl = U.S(U.FS_LG + 5, s)
    sp_ = U.S(2, s) or 1
    wm = sum(p.tw(ch, fl, bold=True) for ch in a2.WORDMARK) + sp_ * (len(a2.WORDMARK) - 1)
    tot = lg + U.S(12, s) + wm + U.S(8, s) + p.tw(a2.WORDMARK_SUB, fl)
    lx = int(cx - tot / 2)
    ly = y + h - U.S(26, s) - lg
    a2._draw_logo(lx, ly, lg, False)
    tx = lx + lg + U.S(12, s)
    p.text(tx, ly + U.S(12, s), a2.WORDMARK, fl, a2.col("txt"), bold=True, spacing=sp_)
    p.text(tx + int(wm) + U.S(8, s), ly + U.S(12, s), a2.WORDMARK_SUB, fl, a2.col("label"))
    fs = U.S(U.FS_SM, s)
    p.text(cx, ly - U.S(22, s), f"v{U.version()} · the first tool of the Mako Suite", fs, a2.col("muted"), 'C')
    th2 = 2 * a2._tab_h(s)                       # the panel's tab rows, none picked: every tab in its colour
    sh = th2 + 2 * U.S(a2.M, s)
    sx, sy = int(cx - pw / 2), int(y + U.S(34, s))
    _shell(sx, sy, pw, sh, s)
    mini_tabs(context, _hits(s), sx + U.S(a2.M, s), sy + sh - U.S(a2.M, s), _iw(s), s, None)
    p.text(cx, y + U.S(12, s), f"{len(a2.ALL_CATS)} tabs, in the order of the job", fs, a2.col("muted"), 'C')


def _pic_header(context, x, y, w, h, s):
    a2, p = A2(), U.P()
    pw = _pw(s)
    sh = _head_h(s) + U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h / 2 - sh / 2 + U.S(12, s))
    _shell(sx, sy, pw, sh, s)
    pos = _head(sx, sy + sh, pw, s)
    fs = U.S(U.FS_XS, s)
    d = U.S(14, s)

    def badge(n, cx, cy):
        p.rr(int(cx - d / 2), int(cy - d / 2), d, d, d / 2, a2.col("btn"))
        p.text(cx, a2.base(cy - d / 2, d, fs), str(n), fs, a2.col("label"), 'C')

    for n, k in enumerate(HEAD_PARTS):           # a number under each part, the same as in the legend
        badge(n + 1, pos[k][0], sy - U.S(14, s))
    rows = [(lambda cx, cy, z, n=n: badge(n, cx, cy), title, job) for n, (title, job) in enumerate((
        ("Fin", "fold to the header + Pivot card"),
        ("MAKO Mesh", "About, What's New, updates"),
        ("Search", "any tool by name · Alt Space"),
        ("Update", "check for a newer Mako, install it"),
        ("Settings", "the add-on preferences"),
        ("Float / Dock", "let it float, or dock it to the corner"),
        ("Collapse", "tuck it into a tab on the edge")), 1)]
    lx = sx + pw + U.S(LEGEND_GAP, s)
    _legend(rows, lx, y + h / 2 + U.S(34, s) * len(rows) / 2, x + w - lx - U.S(4, s), s, pitch=34)


def _pic_pivot(context, x, y, w, h, s, row):
    a2 = A2()
    pw, iw = _pw(s), _iw(s)
    ph = a2._pivot_h(context, _AREA, s, nocaps=False)
    sh = _head_h(s) + U.S(a2.GAP, s) + ph + U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h / 2 - sh / 2)
    _shell(sx, sy, pw, sh, s)
    top = sy + sh
    _head(sx, top, pw, s)
    ptop = top - _head_h(s) - U.S(a2.GAP, s)
    x0 = sx + U.S(a2.M, s)
    a2._draw_pivot(context, _hits(s), _AREA, x0, ptop, iw, s)
    geo = a2._pivot_geom(x0, ptop, iw, s)
    _dim(sx + 1, ptop + 1, pw - 2, top - ptop - 2, s, U.S(U.R_XL, s) - 1)        # the header steps back
    split_y = geo["caption1"][1] - U.S(a2.PV_ROWGAP, s) // 2
    if row == 1:
        _dim(x0, ptop - ph, iw, split_y - (ptop - ph), s)
    else:
        _dim(x0, split_y, iw, ptop - split_y, s)
    J = a2.JOB                                     # the panel's own caption lines where they are short enough
    if row == 1:
        rows = [("Origin", "Origin", "to center, base, top, cursor…"),
                ("Cursor", "Cursor", "the 3D cursor, the same way"),
                ("Mirror X", "Mirror X · Y · Z", "across an axis · first cell: options"),
                ("apply", "Apply L · R · S", "bake location, rotation, scale")]
    else:
        rows = [("Solid", "View", "Wire · Solid · X-Ray"), ("Snap", "Snap", "magnet on / off · its targets"),
                ("Flatten", "Flatten", J["Flatten"][0]), ("Gizmo", "Gizmo", "Fit · Normal · Local · Global"),
                ("Align", "Align", "line parts up or spread them")]
    pitch = 38 if row == 1 else 34
    lx = sx + pw + U.S(LEGEND_GAP, s)
    _legend(rows, lx, y + h / 2 + U.S(pitch, s) * len(rows) / 2, x + w - lx - U.S(4, s), s, pitch=pitch)


def _pic_favs(context, x, y, w, h, s):
    a2, p = A2(), U.P()
    pw, iw = _pw(s), _iw(s)
    favs = example_favs(context)
    fh = U.S(a2.FAV, s)
    sh = U.S(a2.M, s) + U.S(14, s) + fh + U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h / 2 - sh / 2 + U.S(10, s))
    _shell(sx, sy, pw, sh, s)
    x0 = sx + U.S(a2.M, s)
    rtop = sy + U.S(a2.M, s) + fh
    mini_favs(context, x0, rtop, iw, s, favs)
    _fav_pill(x0 + iw, rtop + U.S(14, s), "Hard-surface", s)
    fs = U.S(U.FS_SM, s)
    p.text(sx + pw / 2, sy - U.S(22, s), "The built-in Hard-surface set", fs, a2.col("muted"), 'C')
    lx = sx + pw + U.S(LEGEND_GAP, s)              # the legend: key · tool
    ly = y + h - U.S(12, s)
    kh = U.S(18, s)
    for i, e in enumerate(favs):
        ly -= U.S(31, s)
        U.keycap(lx, ly, str(i + 1), s, h=kh)
        nm = e[1] if e is not None else "empty"
        p.text(lx + kh + U.S(8, s), a2.base(ly, kh, fs), a2._cut(nm, fs, x + w - lx - kh - U.S(12, s)), fs,
               a2.col("label") if e is not None else a2.col("muted"))


def _pic_favsets(context, x, y, w, h, s):
    a2 = A2()
    pw, iw = _pw(s), _iw(s)
    rows = list(a2._favset_rows(context))
    rows = [r for r in rows if r[1] == "set"][:3] + [r for r in rows if r[1] != "set"]   # room for three sets
    dh = a2._drawer_h(rows, s)
    fh = U.S(a2.FAV, s)
    sh = U.S(a2.M, s) + U.S(14, s) + fh + U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h - U.S(14, s) - sh)
    _shell(sx, sy, pw, sh, s)
    x0 = sx + U.S(a2.M, s)
    rtop = sy + U.S(a2.M, s) + fh
    mini_favs(context, x0, rtop, iw, s, example_favs(context))
    _dim(x0, rtop - fh, iw, fh, s, U.S(U.R_MD, s))
    _fav_pill(x0 + iw, rtop + U.S(14, s), "Hard-surface", s, open_=True)
    dy = max(int(sy - U.S(6, s) - dh), int(y + U.S(2, s)))
    a2._draw_drawer(context, _hits(s), _AREA, (x0, dy, iw, dh, "favsets", rows), s)
    lx = sx + pw + U.S(LEGEND_GAP, s)
    _bullets(["Click a set: its 8 tools land on 1–8",
              "Update saves 1–8 into the active set",
              "Import / Export: sets as a .json file",
              "Right-click a set: rename, delete, Use in Edit Mode",
              "Undo load brings back the favorites you had"],
             lx, y + h - U.S(20, s), x + w - lx - U.S(4, s), s)


def _pic_tab(context, x, y, w, h, s, sec):
    a2, p = A2(), U.P()
    pw, iw = _pw(s), _iw(s)
    th2 = 2 * a2._tab_h(s)
    sh = U.S(a2.M, s) + th2 + U.S(a2.GAP, s) + _grid_h(s) + U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h / 2 - sh / 2)
    _shell(sx, sy, pw, sh, s)
    x0 = sx + U.S(a2.M, s)
    top = sy + sh - U.S(a2.M, s)
    c = _hits(s)
    mini_tabs(context, c, x0, top, iw, s, sec)
    mini_grid(context, c, sec, x0, top - th2 - U.S(a2.GAP, s), iw, s)
    hx_ = a2.hx(a2.sec_hex(sec))                   # beside it: the tab's glyph and name, then its families
    lx = sx + pw + U.S(LEGEND_GAP, s)
    lw = x + w - lx - U.S(4, s)
    ly = sy + sh - U.S(6, s)
    gs = U.S(20, s)
    _ico(a2.sec_icon(sec), lx + gs / 2, ly - gs / 2, gs, hx_)
    p.text(lx + gs + U.S(8, s), ly - gs / 2 - U.S(5, s), tab_name(sec), U.S(U.FS_LG, s), a2.col("txt"), bold=True)
    ly -= gs + U.S(16, s)
    fs = U.S(U.FS_SM, s)
    a2._micro(lx, ly, "Families", s=s)
    ly -= U.S(6, s)
    for fam in families(sec):
        ly -= U.S(17, s)
        extra = fam == "Extras"
        p.rr(lx, ly + U.S(2, s), U.S(6, s), U.S(6, s), U.S(2, s), a2.hx(a2.sec_hex(sec), 0.45 if extra else 0.9))
        p.text(lx + U.S(14, s), ly, a2._cut(fam + (" (hidden until +N)" if extra else ""), fs, lw - U.S(14, s)), fs,
               a2.col("muted") if extra else a2.col("label"))


HIST_TOOLBAR = (("up", "Move up"), ("down", "Move down"), ("copy", "Copy"), ("trash", "Delete"), ("record", "Record"))


def _pic_history(context, x, y, w, h, s):
    """The open History of a part, drawn with the History card's own pieces (rows, glyphs, toolbar)."""
    a2, p = A2(), U.P()
    from . import geomops as GO
    pw, iw = _pw(s), _iw(s)
    fs, fm = U.S(U.FS_SM, s), U.S(U.FS_MD, s)
    hh, rh, bs = U.S(a2.HIST_H, s), U.S(a2.HROW_A2, s), U.S(a2.HTOOL, s)
    rows = [(-1, "Base: Cube", "proc", False, ""), (0, GO.TITLES['INSET'], GO.ICONS['INSET'], False, ""),
            (1, GO.TITLES['EXTRUDE'], GO.ICONS['EXTRUDE'], False, ""),
            (2, GO.TITLES['BEVEL'], GO.ICONS['BEVEL'], True, ""),
            (("m", "Cut Cylinder"), "Cut Cylinder", p.MOD_ICONS.get('BOOLEAN', "proc"), False, "live")]
    H = hh + U.S(4, s) + len(rows) * rh + U.S(8, s) + bs + U.S(6, s) + U.S(14, s) + U.S(8, s)
    sh = H + 2 * U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h / 2 - sh / 2)
    _shell(sx, sy, pw, sh, s)
    hx0, top = sx + U.S(a2.M, s), sy + sh - U.S(a2.M, s)
    a2._inset_card(hx0, top - H, iw, H, U.S(U.R_LG, s))
    _ico("History", hx0 + U.S(16, s), top - hh / 2, U.S(a2.ICON_SM, s), a2.hx(a2.BRAND2))
    p.text(hx0 + U.S(30, s), a2.base(top - hh, hh, fm), "History", fm, a2.col("txt"), bold=True)
    p.text(hx0 + iw - U.S(26, s), a2.base(top - hh, hh, fs), "3 steps · 1 modifier", fs, a2.col("muted"), 'R')
    p.text(hx0 + U.S(30, s) + int(p.tw("History", fm, bold=True) + 0.999) + U.S(8, s), a2.base(top - hh, hh, fs),
           "Cube", fs, a2.col("muted"))
    p.chevron(hx0 + iw - U.S(14, s), top - hh / 2, 3.5 * s, a2.col("label"), True)
    yy = top - hh - U.S(4, s)
    for idx, name, ic, sel, tag in rows:
        yy -= rh
        rx, rw = hx0 + U.S(6, s), iw - U.S(12, s)
        is_mod = isinstance(idx, tuple)
        if is_mod:                                  # a hairline where the steps end and the modifiers start
            p.rr(rx + U.S(6, s), yy + rh - 1, rw - U.S(12, s), 1, 0, a2.col("border"))
        if sel:
            a2._sel_card(rx, yy + U.S(1, s), rw, rh - U.S(2, s), U.S(U.R_MD, s), a2.col("inset"))
            _ico("grip", rx + U.S(8, s), yy + rh / 2, U.S(12, s), a2.col("muted"))
        elif is_mod:
            p.text(rx + U.S(8, s), a2.base(yy, rh, fs), "M", fs, a2.hx("b69cff"), 'C', bold=True)
        elif idx >= 0:
            p.text(rx + U.S(8, s), a2.base(yy, rh, fs), str(idx + 1), fs, a2.col("muted"), 'C')
        p._row_icon(ic, name, rx + U.S(18, s), int(yy + (rh - U.S(16, s)) / 2), U.S(16, s), 1.0,
                    "b69cff" if is_mod else a2.BRAND2)
        right = rx + rw - U.S(26, s) - (U.S(22, s) if sel else 0)
        if tag:
            tw_ = int(p.tw(tag, fs) + 0.999)
            tx_ = right - tw_ - U.S(12, s)
            a2._card(tx_, yy + (rh - U.S(16, s)) // 2, tw_ + U.S(10, s), U.S(16, s), U.S(8, s), a2.col("btn"),
                     a2.col("border"))
            p.text(tx_ + U.S(5, s), a2.base(yy + (rh - U.S(16, s)) // 2, U.S(16, s), fs), tag, fs, a2.col("muted"))
            right = tx_ - U.S(4, s)
        p.text(rx + U.S(40, s), a2.base(yy, rh, fs), a2._cut(name, fs, right - (rx + U.S(40, s))), fs,
               a2.col("txt") if sel else a2.col("label"))
        if sel:
            _ico("close", rx + rw - U.S(37, s), yy + rh / 2, U.S(12, s), a2.col("muted"))
        if idx != -1:
            p._eye(rx + rw - U.S(13, s), yy + rh / 2, 6 * s, a2.col("label"), True)
    yy -= U.S(8, s) + bs
    bx = hx0 + U.S(8, s)
    c = _hits(s)
    for icon, title in HIST_TOOLBAR:
        a2._ibtn(c, bx, yy, bs, bs, icon, ("hist", title), title, "", s)
        bx += bs + U.S(4, s)
    rest_x = bx + U.S(4, s)
    rw_ = hx0 + iw - U.S(8, s) - rest_x
    a2._card(rest_x, yy, rw_, bs, U.S(U.R_MD, s), p._mix(a2.hx(a2.G["danger"]), a2.col("btn"), 0.10),
             a2.hx(a2.G["danger"], 0.7))
    lab = "Delete History" if rw_ >= p.tw("Delete History", fs) + U.S(16, s) else "Delete all"
    p.text(rest_x + rw_ // 2, a2.base(yy, bs, fs), lab, fs, a2.hx("ff8a90"), 'C', bold=True)
    yy -= U.S(6, s) + U.S(14, s)
    a2._micro(hx0 + iw // 2, a2.base(yy, U.S(14, s), fs), "Drag a step to reorder it · its values: balloon",
              align='C', s=s)
    lx = sx + pw + U.S(LEGEND_GAP, s)
    _bullets(["Click a step: change its values in its balloon",
              "Hover a step: see the part as it was then",
              "Drag the grip to reorder · eye: off · ×: delete",
              "Record turns hand edits into a step",
              "Right-click: rename, turn off, Bake up to Here",
              "M rows are live modifiers, after the steps"],
             lx, y + h / 2 + U.S(100, s), x + w - lx - U.S(4, s), s)


def search_rows(query="bevel", n=4):
    from . import palette as PL
    try:
        return PL.search(query, recent=[], favs=[], limit=n)
    except Exception:
        return []


def _pic_search(context, x, y, w, h, s):
    """The command palette (palette.draw_overlay's own rows and colours) for “bevel”, the first result picked."""
    from . import palette as PL
    a2, p = A2(), U.P()
    lst = search_rows()
    pw = min(w - U.S(16, s), U.S(440, s))
    ih, rh, fh = U.S(PL.INPUT_H, s), U.S(PL.ROW_H, s), U.S(36, s)
    ch = ih + U.S(4, s) + len(lst) * rh + U.S(4, s) + fh
    cx0 = int(x + w / 2 - pw / 2)
    cy0 = int(y + h / 2 - ch / 2)
    U.panel_card(cx0, cy0, pw, ch, s)
    pad = U.S(12, s)
    iy = cy0 + ch - ih
    fsl = U.S(U.FS_LG, s)
    _ico("Search", cx0 + pad + U.S(8, s), iy + ih / 2, U.S(16, s), a2.hx(a2.BRAND))
    tx = cx0 + pad + U.S(24, s)
    p.text(tx, a2.base(iy, ih, fsl), "bevel", fsl, a2.col("txt"))
    p.rr(tx + int(p.tw("bevel", fsl)) + 1, iy + U.S(13, s), max(1, U.S(1.5, s)), ih - U.S(26, s), 0,
         a2.hx(a2.BRAND))
    p.text(cx0 + pw - pad, a2.base(iy, ih, U.S(U.FS_SM, s)), f"{len(search_rows('bevel', 999))} tools",
           U.S(U.FS_SM, s), a2.col("muted"), 'R')
    p.rr(cx0 + 1, iy, pw - 2, 1, 0, a2.col("border"))
    ry = iy - U.S(4, s)
    for i, e in enumerate(lst):
        ry -= rh
        sel = i == 0
        if sel:
            U.card(cx0 + U.S(6, s), ry + 1, pw - U.S(12, s), rh - 2, U.S(U.R_LG, s), a2.col("hover"),
                   a2.col("hover_line"))
            p.rr(cx0 + U.S(6, s), ry + U.S(9, s), U.S(2, s), rh - U.S(18, s), 0, a2.hx(a2.BRAND))
        shx = PL._sec_hex(e["section"])
        bx = cx0 + pad + U.S(2, s)
        cs = U.S(24, s)
        p.rr(bx, ry + (rh - cs) // 2, cs, cs, U.S(U.R_MD, s), a2.col("btn"))
        PL._entry_icon(e, bx + cs / 2, ry + rh / 2, U.S(16, s), a2.hx(shx))
        lf, gf = U.S(U.FS_MD, s), U.S(U.FS_SM, s)
        right = cx0 + pw - pad
        p.text(right, a2.base(ry, rh, gf), e["section"], gf, a2.hx(shx, 0.9) if sel else a2.col("muted"), 'R')
        room = right - p.tw(e["section"], gf) - U.S(16, s) - (bx + cs + U.S(10, s))
        p.text(bx + cs + U.S(10, s), a2.base(ry, rh, lf), a2._cut(e["label"], lf, room), lf,
               a2.col("txt") if sel else a2.col("label"))
    fy = cy0 + U.S(4, s)
    p.rr(cx0 + 1, fy + fh - U.S(4, s), pw - 2, 1, 0, a2.col("border"))
    kx, kh = cx0 + pad, U.S(16, s)
    ky = fy + (fh - U.S(4, s) - kh) // 2
    for combo, what in (("↑ ↓", "move"), ("Enter", "run"), ("Ctrl+1–8", "favorite"), ("Esc", "close")):
        kx += U.draw_keycaps(kx, ky, combo, s, h=kh)
        kx += U.text(kx + U.S(2, s), a2.base(ky, kh, U.S(U.FS_XS, s)), what, U.S(U.FS_XS, s),
                     a2.col("muted")) + U.S(14, s)


def help_tiles(context):
    """Display › Help: the panel's tiles of that family, in its order."""
    return [r for r in A2()._tiles(context, ["visual"]) if r[2] == "Help"]


def _pic_help(context, x, y, w, h, s):
    a2, p = A2(), U.P()
    pw, iw = _pw(s), _iw(s)
    rows = help_tiles(context)
    th, nh, gh = U.S(a2.TILE_H, s), U.S(a2.NOTE_H, s), U.S(a2.GROUP_H, s)
    sh = U.S(a2.M, s) + gh + th + U.S(4, s) + nh + U.S(a2.M, s)
    sx = x + U.S(8, s)
    sy = int(y + h / 2 - sh / 2 + U.S(24, s))
    _shell(sx, sy, pw, sh, s)
    x0 = sx + U.S(a2.M, s)
    top = sy + sh - U.S(a2.M, s)
    title = "Help"                                   # the expanded grid's family label and rule
    a2._micro(x0 + U.S(4, s), top - gh + U.S(4, s), title, s=s)
    tw_ = int(p.tw(title, U.S(U.FS_SM, s)) + 0.999)
    p.rr(x0 + U.S(4, s) + tw_ + U.S(8, s), top - gh + U.S(8, s), iw - tw_ - U.S(16, s), 1, 0, a2.col("border", 0.7))
    cols = a2._cols(x0, iw)
    c = _hits(s)
    placed = [(("tile", r[0], r[1], r[2], 1), i, 0) for i, r in enumerate(rows[:a2.COLS])]
    rooms = a2._label_rooms(placed, cols, s)
    ty = top - gh - th
    for it, ci, row in placed:
        a2._tile(context, c, it[1], it[2], it[3], cols[ci][0], ty, cols[ci][1], s, it[3], rooms.get((row, ci)))
    ny = ty - U.S(4, s) - nh                          # the tip line while Take the Tour is hovered
    fs = U.S(U.FS_SM, s)
    if rows:
        t = rows[0][1]
        tw2 = int(p.tw(t["text"], fs, bold=True) + 0.999)
        p.text(x0 + U.S(4, s), a2.base(ny, nh, fs), t["text"], fs, a2.col("txt"), bold=True)
        p.text(x0 + U.S(4, s) + tw2 + U.S(6, s), a2.base(ny, nh, fs),
               a2._cut(a2._first_sentence(t.get("tip") or ""), fs, iw - tw2 - U.S(14, s)), fs, a2.col("label"))
    ky = sy - U.S(40, s)                              # under it: the keys of the shortcut sheet
    kx = sx + U.S(4, s)
    kx += U.draw_keycaps(kx, ky, "?", s)
    kx += U.text(kx + U.S(4, s), a2.base(ky, U.S(18, s), fs), "or", fs, a2.col("muted")) + U.S(10, s)
    kx += U.draw_keycaps(kx, ky, "F1", s)
    U.text(kx + U.S(6, s), a2.base(ky, U.S(18, s), fs), "hold: every key · tap: pin", fs, a2.col("muted"))
    lx = sx + pw + U.S(LEGEND_GAP, s)
    _bullets(["Hover any tool: its name, job and key on the tip line",
              "Shortcut Sheet: every Mako key of your mode",
              "Report a Bug sends your system details with it",
              "MAKO Mesh in the header: What's New",
              "Start: Create › Edit › Hard S"],
             lx, y + h / 2 + U.S(84, s), x + w - lx - U.S(4, s), s)


def _pic_new(x, y, w, h, s):
    """What's new: the header's own fin and the MAKO Mesh wordmark, with the version under it."""
    from . import panel as PNL
    lg = U.S(40, s)
    fs = U.S(U.FS_LG, s) + U.S(5, s)
    sp = 2.5 * s
    mark = A2().WORDMARK
    sub = A2().WORDMARK_SUB or ""
    wm = sum(PNL.tw(ch, fs, bold=True) for ch in mark) + sp * (len(mark) - 1)
    ws = PNL.tw(sub, fs) if sub else 0
    gap, gap2 = U.S(12, s), U.S(7, s)
    total = lg + gap + wm + (gap2 + ws if sub else 0)
    lx = round(x + (w - total) / 2)
    ly = round(y + h / 2 - U.S(2, s))
    try:
        A2()._draw_logo(lx, ly, lg, False)
    except Exception:
        _ico("Update", lx + lg / 2, ly + lg / 2, lg, U.hx(U.BRAND))
    tx = lx + lg + gap
    ty = ly + (lg - fs) / 2 + U.S(1, s)
    for ch in mark:                                           # letter-spaced, bold: the header's wordmark
        PNL.text(tx, ty, ch, fs, U.col("txt"), bold=True)
        tx += PNL.tw(ch, fs, bold=True) + sp
    if sub:
        PNL.text(tx - sp + gap2, ty, sub, fs, U.hx(U.BRAND))
    ver = "Version " + U.version()
    vf = U.S(U.FS_SM, s)
    vw = U.tw(ver, vf) + U.S(20, s)
    vh = U.S(20, s)
    vx, vy = x + (w - vw) / 2, y + h / 2 - U.S(34, s)
    U.rr(vx, vy, vw, vh, vh / 2, U.hx(U.BRAND, 0.16))
    U.text(x + w / 2, vy + U.S(6, s), ver, vf, U.col("txt"), 'C')


def _illustration(key, x, y, w, h, s, card=None):
    """A card's picture, drawn with the panel's own pieces and colours on the inset well."""
    U.rr(x, y, w, h, U.S(U.R_LG, s), U.col("inset"))
    cx, cy = x + w / 2, y + h / 2
    if key == "new":
        _pic_new(x, y, w, h, s)
        return
    context = bpy.context
    pics = {"intro": _pic_intro, "header": _pic_header, "favs": _pic_favs, "favsets": _pic_favsets,
            "history": _pic_history, "search": _pic_search, "help": _pic_help}
    try:
        with _as_panel():
            if key in pics:
                pics[key](context, x, y, w, h, s)
            elif key in ("pivot1", "pivot2"):
                _pic_pivot(context, x, y, w, h, s, 1 if key == "pivot1" else 2)
            elif key == "tab":
                _pic_tab(context, x, y, w, h, s, card["sec"])
    except Exception as e:                      # a picture must never take the tour down: the words still show
        _errors.append(((card or {}).get("sec") or key, repr(e)))
        print("Mako tour picture:", key, e)
    finally:
        try:
            import gpu
            gpu.state.scissor_test_set(False)
        except Exception:
            pass


def card_rect(region, s, h):
    w = min(U.S(CARD_W, s), region.width - U.S(32, s))
    x = (region.width - w) // 2
    y = max(U.S(16, s), (region.height - h) // 2)
    return x, y, w, h


def _draw():
    st = _st
    if not st["on"]:
        return
    region = bpy.context.region
    if region is None or region.as_pointer() != st["region"]:
        return
    try:
        draw_card(region, U.scale())
    except Exception as e:
        print("Mako tour draw:", e)


def card_lines(i, bf, width):
    """The words of tour card i wrapped to `width`, every line (the card shows BODY_LINES at most)."""
    k = (i, bf, int(width))
    if k not in _wrap_cache:
        _wrap_cache[k] = U.wrap(CARDS[i]["body"], bf, width, 99)
    return _wrap_cache[k]


def _content(region, s, lean=False):
    """lean: a view too short even at the smallest scale: no key row, no picture. Every tour card gets the height
    of the tallest one, so the buttons stay put while you page through."""
    st = _st
    pad = U.S(24, s)
    tf, bf = U.S(U.FS_LG, s), U.S(U.FS_MD, s)
    w0 = min(U.S(CARD_W, s), region.width - U.S(32, s))
    tour = st["mode"] == 'TOUR'
    lh = U.S(18, s)
    cd = None
    if tour:
        i = max(0, min(st["i"], len(CARDS) - 1))
        cd = CARDS[i]
        kicker = f"{i + 1} / {len(CARDS)} · {cd['kicker']}"
        title, keys, ill = cd["title"], cd["keys"], cd["key"]
        blines = card_lines(i, bf, w0 - 2 * pad)[:BODY_LINES]
        n_lines = max(min(len(card_lines(j, bf, w0 - 2 * pad)), BODY_LINES) for j in range(len(CARDS)))
        any_keys = any(c_["keys"] for c_ in CARDS)
        items = []
    else:
        ttl, items = whats_new()
        kicker, title, keys, ill = "What's new · " + U.version(), ttl, (), "new"
        blines, n_lines, any_keys = [], 0, False
    illu_h = U.S(ILLU_H if tour else ILLU_NEW, s)
    if lean:
        keys, any_keys, illu_h = (), False, U.S(4, s)
    item_lines = [U.wrap(it, bf, w0 - 2 * pad - U.S(14, s), 2) for it in items]
    h = (pad // 2 + illu_h + U.S(20, s) + U.S(18, s) + U.S(24, s) + n_lines * lh
         + sum(len(L) * lh + U.S(6, s) for L in item_lines)
         + (U.S(36, s) if (keys or any_keys) else 0) + U.S(20, s) + U.S(32, s) + pad)
    return h, (pad, tf, bf, tour, kicker, title, keys, ill, blines, illu_h, lh, item_lines, cd)


def fit_scale(region, s):
    """The card's scale: the UI scale, or smaller (down to 60 %) so the whole card fits the view."""
    s0 = s
    if region.width - U.S(32, s0) < U.S(CARD_W, s):      # a narrow view: the card's scale, not its layout, gives
        s = max(min(1.0, s0), s0 * 0.6, (region.width - U.S(32, s0)) / CARD_W)
    for _ in range(6):
        h, _d = _content(region, s)
        avail = region.height - U.S(32, s0)
        lo = min(s, max(min(1.0, s0), s0 * 0.6))
        if h <= avail or s <= lo + 1e-6:
            break
        s = max(lo, s * max(0.8, avail / h))
    return s


def _fits(region, s, lean):
    return _content(region, s, lean)[0] <= region.height - U.S(16, s)


def kicker_hex(cd):
    """A tab's card says its name in the tab's colour; the others in the brand blue."""
    if cd is not None and cd.get("sec"):
        try:
            return A2().sec_hex(cd["sec"])
        except Exception:
            pass
    return U.BRAND2


def draw_card(region, s):
    st = _st
    U.tone()
    hits = st["hits"] = {}
    s = fit_scale(region, s)
    lean = not _fits(region, s, False)
    h, (pad, tf, bf, tour, kicker, title, keys, ill, blines, illu_h, lh, item_lines, cd) = _content(region, s, lean)
    h = min(h, region.height - U.S(16, s))
    x, y, w, h = card_rect(region, s, h)
    hits["card"] = (x, y, w, h)
    U.scrim(region, 0.45)
    U.panel_card(x, y, w, h, s)
    top = y + h - pad // 2
    if not lean:                               # (a very short view: the words, no picture)
        _illustration(ill, x + pad // 2, top - illu_h, w - pad, illu_h, s, cd)
    cy = top - illu_h - U.S(20, s)
    kf = U.S(U.FS_SM, s)
    U.text(x + pad, cy - U.S(4, s), kicker.upper(), kf, U.hx(kicker_hex(cd)))
    cy -= U.S(18, s)
    U.text(x + pad, cy - U.S(14, s), title, tf, U.col("txt"))
    cy -= U.S(24, s)
    for ln in blines:
        cy -= lh
        U.text(x + pad, cy + U.S(4, s), ln, bf, U.col("label"))
    for L in item_lines:
        for j, ln in enumerate(L):
            cy -= lh
            if j == 0:
                U.rr(x + pad, cy + U.S(8, s), U.S(5, s), U.S(5, s), U.S(3, s), U.hx(U.BRAND))
            U.text(x + pad + U.S(14, s), cy + U.S(4, s), ln, bf, U.col("label"))
        cy -= U.S(6, s)
    by = y + pad - U.S(4, s)
    bh = U.S(32, s)
    if keys:                                   # the key row sits at the same place on every card
        ky = by + bh + U.S(22, s)
        kx = x + pad
        for combo, what in keys:
            kw_ = U.keycaps_width(combo, s) + U.tw(what, U.S(U.FS_SM, s)) + U.S(3, s)
            if kx + kw_ > x + w - pad:
                break                          # a narrow card: the chips that fit, whole
            kx += U.draw_keycaps(kx, ky, combo, s)
            kx += U.text(kx + U.S(3, s), U.base(ky, U.S(18, s), U.S(U.FS_SM, s)), what,
                         U.S(U.FS_SM, s), U.col("muted")) + U.S(18, s)
    # footer: progress dots (click one to jump; the tab cards' in their tab colours) · Skip / Back · Next
    hov = st.get("hover")
    if tour:
        n = len(CARDS)
        dw_off, dw_on, dg = U.S(5, s), U.S(14, s), U.S(4, s)
        dx = x + pad
        for i in range(n):
            on = i == st["i"]
            dw = dw_on if on else dw_off
            hv = hov == f"dot{i}"
            if on:
                c_ = U.hx(U.BRAND)
            elif CARDS[i].get("sec"):
                c_ = U.hx(kicker_hex(CARDS[i]), 0.95 if hv else 0.5)
            else:
                c_ = U.col("label") if hv else U.col("hover_line")
            U.rr(dx, by + bh // 2 - U.S(2.5, s), dw, U.S(5, s), U.S(2.5, s), c_)
            hits[f"dot{i}"] = (dx - dg // 2, by, dw + dg, bh)
            dx += dw + dg
        last = st["i"] == n - 1
        nw = U.S(112, s)
        U.button(hits, x + w - pad - nw, by, nw, bh, "Start modeling" if last else "Next", s, primary=True,
                 hov=hov == "next", key="next")
        sw = U.S(72, s)
        if st["i"] > 0:
            U.button(hits, x + w - pad - nw - U.S(8, s) - sw, by, sw, bh, "Back", s, hov=hov == "back", key="back")
        if not last:
            sk = U.S(U.FS_MD, s)
            sx = x + w - pad - nw - U.S(8, s) - (sw + U.S(8, s) if st["i"] > 0 else 0) - U.S(64, s)
            hits["skip"] = (sx, by, U.S(64, s), bh)
            U.text(sx + U.S(32, s), U.base(by, bh, sk), "Skip tour", sk,
                   U.col("txt") if hov == "skip" else U.col("muted"), 'C')
    else:
        nw = U.S(96, s)
        U.button(hits, x + w - pad - nw, by, nw, bh, "Got it", s, primary=True, hov=hov == "next", key="next")
        tw2 = U.S(120, s)
        U.button(hits, x + w - pad - nw - U.S(8, s) - tw2, by, tw2, bh, "Take the tour", s, hov=hov == "tour",
                 key="tour")


# ---------------------------------------------------------------------------
# the cards, in the panel's order
# ---------------------------------------------------------------------------

def _tab_card(sec, name):
    """A tab's card: its text from TAB_CARDS, or (a tab added later) one made from its purpose and families."""
    t = TAB_CARDS.get(sec)
    if t is not None:
        return dict(t)
    try:
        pur = A2().tab_purpose(sec) or ""
    except Exception:
        pur = ""
    fams = [f for f in families(sec) if f != "Extras"]
    body = (pur.rstrip(".") + ". " if pur else "") + \
        (f"Its families: {', '.join(fams)}. " if fams else "") + \
        "Hover any tile: the tip line under the grid says what it does and its key."
    return dict(title=f"{name}: " + (pur.split(":")[0].split(",")[0].lower() if pur else "its tools"),
                body=body, names=(), keys=())


def build_cards():
    """The tour: the fixed cards, one card per tab of the panel (panel_a2.CATS + CATS2, as they are now), then the
    History, Search and Help cards. Texts may say {tabs}: the number of tabs."""
    cats = A2().ALL_CATS
    fill = {"tabs": len(cats)}
    out = [dict(c, body=c["body"].format(**fill)) for c in _BEFORE]
    for _k, sec, name in cats:
        out.append(dict(_tab_card(sec, name), key="tab", sec=sec, kicker=f"{name} tab"))
    out += [dict(c, body=c["body"].format(**fill)) for c in _AFTER]
    for c in out:
        c.setdefault("names", ())
    return tuple(out)


CARDS = build_cards()


def card_index(key, sec=None):
    return next((i for i, c in enumerate(CARDS) if c["key"] == key and (sec is None or c.get("sec") == sec)), None)
def show(context, region, mode='TOUR'):
    try:                                     # one layer at a time: the panel's drawers / cards close
        from . import panel as _P
        _P.close_overlays()
    except Exception:
        pass
    _st.update(on=True, region=region.as_pointer(), mode=mode, i=0, hover=None, t0=time.time())
    if _handle[0] is None:
        _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')
    region.tag_redraw()


def hide():
    _st["on"] = False
    if _handle[0] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        _handle[0] = None


def act(what):
    """Next / Back / Skip / Tour / dotN (jump to card N). Returns True when the overlay closes."""
    st = _st
    if what == "next":
        if st["mode"] == 'TOUR' and st["i"] < len(CARDS) - 1:
            st["i"] += 1
            return False
        if st["mode"] == 'TOUR':
            mark_tour_done()
        else:
            mark_seen()
        hide()
        return True
    if what == "back":
        st["i"] = max(0, st["i"] - 1)
        return False
    if what == "skip":
        if st["mode"] == 'TOUR':
            mark_tour_done()
        else:
            mark_seen()
        hide()
        return True
    if what == "tour":
        mark_seen()
        st.update(mode='TOUR', i=0)
        return False
    if what.startswith("dot") and what[3:].isdigit():      # a progress dot: jump to that card
        st["i"] = max(0, min(int(what[3:]), len(CARDS) - 1))
        return False
    return False


class MODPRO_OT_tour(bpy.types.Operator):
    """Show the Mako tour (one card per part of the panel and per tab) or what's new in this version"""
    bl_idname = "modpro.tour"
    bl_label = "Mako Tour"

    mode: EnumProperty(name="Mode", items=[('TOUR', "Tour", "A short walk through the panel"),
                              ('WHATS_NEW', "What's New", "What this version added")], default='TOUR')

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        self.region = region
        show(context, region, self.mode)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        return self.invoke(context, None)

    def _redraw(self):
        try:
            self.region.tag_redraw()
        except ReferenceError:
            pass

    def modal(self, context, event):
        st = _st
        if not st["on"]:
            self._redraw()
            return {'FINISHED'}
        try:
            mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        except ReferenceError:
            hide()
            return {'CANCELLED'}
        t, v = event.type, event.value
        if t == 'MOUSEMOVE':
            h = next((k for k, r in st["hits"].items() if k != "card" and U.inside(r, mx, my)), None)
            if h != st.get("hover"):
                st["hover"] = h
                self._redraw()
            return {'RUNNING_MODAL'}
        if v != 'PRESS':
            return {'RUNNING_MODAL'} if t not in {'TIMER', 'INBETWEEN_MOUSEMOVE'} else {'PASS_THROUGH'}
        what = None
        if t in {'LEFTMOUSE', 'RIGHTMOUSE'}:
            card_ = (st.get("hits") or {}).get("card")
            if card_ and not U.inside(card_, mx, my):
                what = "skip"                   # a click away from the card closes it (Esc does the same)
            elif t == 'LEFTMOUSE':
                what = next((k for k, r in st["hits"].items() if k != "card" and U.inside(r, mx, my)), None)
            if what is None:
                return {'RUNNING_MODAL'}
        elif t in {'RET', 'NUMPAD_ENTER', 'RIGHT_ARROW', 'SPACE'}:
            what = "next"
        elif t in {'LEFT_ARROW', 'BACK_SPACE'}:
            what = "back"
        elif t == 'ESC':
            what = "skip"
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'MIDDLEMOUSE'}:
            return {'PASS_THROUGH'}
        if what is None:
            return {'RUNNING_MODAL'}
        closed = act(what)
        self._redraw()
        return {'FINISHED'} if closed else {'RUNNING_MODAL'}


classes = (MODPRO_OT_tour,)


def _first_view():
    wm = bpy.context.window_manager
    for win in getattr(wm, "windows", ()):
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                reg = next((r for r in area.regions if r.type == 'WINDOW'), None)
                if reg is not None and reg.width > 300 and reg.height > 300:
                    return win, area, reg
    return None


def _prior_version():
    """The version in Mako's settings backup (written by every Mako since 0.37), if it is older than this one."""
    try:
        from . import support
        data = support.load_settings_file() or {}
        return data.get("updated_from") or data.get("version") or None
    except Exception:
        return None


def _auto(tries=[0]):
    """After install (or an update): the tour or What's new, once, in the first big 3D view."""
    try:
        mode = should_show(U.load(), U.version(), _prior_version())
    except Exception:
        return None
    if mode is None:
        return None
    got = _first_view()
    if got is None:
        tries[0] += 1
        return 2.0 if tries[0] < 15 else None
    win, area, reg = got
    try:
        with bpy.context.temp_override(window=win, area=area, region=reg):
            bpy.ops.modpro.tour('INVOKE_DEFAULT', mode=mode)
    except Exception as e:
        print("Mako tour:", e)
    return None


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if not bpy.app.background:
        bpy.app.timers.register(_auto, first_interval=2.5)


def unregister():
    hide()
    if bpy.app.timers.is_registered(_auto):
        bpy.app.timers.unregister(_auto)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
