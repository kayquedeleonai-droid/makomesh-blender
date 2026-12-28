"""Rebuild the Mako Mesh manual in one command.

    python3 manual/src/build.py [--no-snapshot] [--pdf] [--check]

1. Snapshot (skipped with --no-snapshot, or when Blender's `bpy` module isn't installed): reads the add-on from Blender
   (tools/addon_snapshot.py) into manual/src/_data/addon.json — tool names, tooltips, icons, keys, the panel's tabs
   and families. The add-on is MAKO_ADDON (default <repo>/modpro).
2. Build (tools/build_manual.py): manual/src/pages/*.md + template.html -> manual/*.html, print.html,
   assets/search-index.js, redirects for pages that left the manual. --pdf also writes the PDF (Playwright).
3. --check: runs the manual sync test (tests/test_manual_sync.py of the add-on QA folder, MAKO_TESTS).

Edit only the Markdown in manual/src/pages/ (and images in manual/src/img/); never the built HTML."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "../..")))   # the folder with modpro/
import os, sys, shutil, subprocess, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
ADDON = os.environ.get("MAKO_ADDON", os.path.join(REPO, "modpro"))
args = sys.argv[1:]
env = dict(os.environ, MAKO_ADDON=ADDON)

if "--no-snapshot" not in args and importlib.util.find_spec("bpy") is not None:
    data = os.path.join(HERE, "_data", "addon.json")
    if os.path.exists(data):
        shutil.copy(data, os.path.join(HERE, "_data", "addon.prev.json"))
    r = subprocess.run([sys.executable, os.path.join(HERE, "tools", "addon_snapshot.py"), "--addon", ADDON, "--out", data],
                       env=env, capture_output=True, text=True, timeout=900)
    print([ln for ln in r.stdout.splitlines() if ln.startswith("snapshot:")] or r.stdout[-1500:] + r.stderr[-1500:])
    if r.returncode != 0:
        sys.exit("snapshot failed")
elif "--no-snapshot" not in args:
    print("no bpy module: building from the existing snapshot (manual/src/_data/addon.json)")

r = subprocess.run([sys.executable, os.path.join(HERE, "tools", "build_manual.py")] + (["--pdf"] if "--pdf" in args else []),
                   env=env)
if r.returncode != 0:
    sys.exit(r.returncode)

if "--check" in args:
    tests = os.environ.get("MAKO_TESTS", (_ROOT + "/tests"))
    r = subprocess.run([sys.executable, os.path.join(tests, "test_manual_sync.py")],
                       env=dict(env, QA_ROOT=os.environ.get("QA_ROOT", os.path.dirname(ADDON))))
    sys.exit(r.returncode)
