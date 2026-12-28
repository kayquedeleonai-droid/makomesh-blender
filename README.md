<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="branding/mako-lockup-dark.svg">
    <img src="branding/mako-lockup-light.svg" width="360" alt="Mako Mesh">
  </picture>
</p>
<p align="center"><b>Hard-surface modeling for Blender, with a History you can edit.</b><br>
Blender 4.5 LTS+ · tested on 4.5, 5.0–5.3 · GPL-3.0-or-later</p>

---

Mako Mesh puts a fast, compact panel inside the 3D view and turns every Edit Mode action into a step you can change later. Model a part, go back to the third step, make the extrude deeper — everything after it rebuilds. Around that core: live cuts, smart bevels, an inset that never folds, Quad Draw retopology, and a Library of materials and your own kits.

## Highlights

- **Editable History** — extrude, inset, bevel, flatten, bridge… each one a step. Change values, reorder, turn off, copy to other parts; hover a step to see a ghost of the part at that point.
- **Smart Inset** — Blender's inset, minus the overlaps: short edges merge, crowded vertices stop before crossing.
- **Quad Draw** — dots, quads, loops, strips, relax brush, patches, contours, live symmetry, on a sculpt or on a plane.
- **Instant Cut & live cutters** — draw a cut and it's done; or keep the cutter live and move it later. Clean + Bevel fixes boolean leftovers.
- **Check Mesh & Export Ready** — rig-ready checks with Select buttons; one-click GLB / FBX (Unity, Unreal) / STL / OBJ / USD and Alembic cages.
- **Find anything** — **Alt+Space** command palette, **?** shortcut sheet, favorites on **1–8** with favorite sets, workspace profiles you can share with a team.
- **One panel, every tool one click away** — two rows of tabs (Create · Curves · Cuts · Finish · Retopo · Measure / Origin · Edit · Deform · Display · Library), a Pivot card with a Snap button.

## Install

1. Download `Mako-Mesh-<version>.zip` from [Releases](../../releases).
2. Blender: *Edit › Preferences › Get Extensions › ⌄ › Install from Disk…* and pick the zip.
3. A short tour opens in the 3D view. Press **Alt+Space** and type what you need.

## Updates

Mako checks for new versions when Blender starts (needs *Preferences › System › Network › Allow Online Access*). A banner in the panel offers **Update**: it installs in the same session, with no restart, and keeps your favorites, favorite sets, profiles, theme and preferences. After an update, a card lists what's new.

You can also add the repository to Blender: *Get Extensions › Repositories › + › Add Remote Repository*:

```
https://kayquedeleonai-droid.github.io/makomesh-blender/index.json
```

## Learn

- [Manual](https://kayquedeleonai-droid.github.io/makomesh-blender/manual/) — one page per area, every tool, every shortcut; `manual/print.html` is the whole manual on one page. Source: `manual/src/pages/*.md`, rebuilt with `python3 manual/src/build.py`.
- Hold **?** (or **F1**) over the viewport for every key, with the ones for your mode highlighted.
- One-minute videos: History · Smart Inset · Quad Draw · Instant Cut · Dense meshes.

## Shortcuts you'll use daily

| Keys | |
|---|---|
| **Alt+Space** | Command palette |
| **1–8** | Favorites |
| **? / F1** | Shortcut sheet |
| **E · I · Ctrl+B** | Extrude · Smart Inset · Bevel as History steps |
| **Shift+Alt+A** | Pie menu |

## For developers

- `modpro/` — the add-on. Its extension id stays `modpro` so settings and files from every older version keep working.
- `tools/make_repo.py` — builds the extension repository (`index.json` + zip).
- **Publishing**: raise `version` in `modpro/blender_manifest.toml`, add a section on top of `CHANGELOG.md` (its first line is the update note and the What's new card's title), push to `main`. `.github/workflows/publish.yml` builds the zip, creates the Release and publishes `index.json` on GitHub Pages.

## License

Mako Mesh · Copyright (C) 2026 Kayque Deleon · part of the Mako Suite.

Mako Mesh is free software under the **GNU General Public License v3.0 or later** ([LICENSE](LICENSE)), the license Blender add-ons that use Blender's Python API must use. You may use, study, share and change it; versions you distribute must stay under the same license and come with their source.
