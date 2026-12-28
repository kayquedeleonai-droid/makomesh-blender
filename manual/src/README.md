# Manual sources

Edit only these: `pages/*.md` (one page each; front matter `title`, `slug`, `group`, `cat`, `summary`) and the images
in `img/`. Never edit the built `manual/*.html`.

```
python3 manual/src/build.py            # snapshot of the add-on (when Blender's bpy module is installed) + build
python3 manual/src/build.py --pdf      # also the PDF (needs Playwright + Chromium)
QA_ROOT=<folder with modpro/> python3 <QA>/tests/test_manual_sync.py     # the release gate: must print 0 BAD
python3 manual/src/tools/manual_sync.py --out manual/sync-report.md      # detailed card-by-card report
```

- `tools/addon_snapshot.py` reads the add-on from Blender into `_data/addon.json` (tabs, families and tiles as the
  panel shows them, tooltips, keys, preferences). Tool names, descriptions and the "Every … tool" grids come from it.
- `tools/build_manual.py` renders the pages with `template.html`, writes `print.html` (the whole manual on one page),
  `assets/search-index.js`, and a redirect for each page that left the manual (`REDIRECTS`: `sheet-rig.html`).
- `_data/desc_overrides.json`: tooltips the manual shows instead of the add-on's while the code text is outdated.
- `tools/shots/`: re-render the panel and overlay screenshots (`run_panel_shots.sh`, `gx_shots.py`); copy them into
  `img/panel/` and `img/ui/` and look at every one before publishing.

Every release: the changelog entry, then `build.py`, then the test. A tool that leaves the panel must leave the
manual (the test knows `palette.HIDDEN` and a list of removed names); a new tile or family must be named in a page.
