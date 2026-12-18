# Mako Mesh

A Blender add-on (Blender 4.2+, tested on 5.3) for fast hard-surface and organic modeling: an editable construction History, live cuts and G2 bevels, Panel Lines, Smooth Subdivide, rigs, nature, simulation, a parts and materials library, and a fast panel drawn in the 3D view.

## Install

1. Download the newest `Mako-Mesh-<version>.zip` from [Releases](../../releases).
2. In Blender: Edit → Preferences → Get Extensions → ⌄ menu → **Install from Disk…**, and choose the zip.

## Updates

Mako checks for new versions by itself when Blender starts (Preferences → System → Network → **Allow Online Access** must be on). When there is one, a green banner appears in the Mako panel. **Update** installs it in the same session, and your favorites, section order, theme and preferences are kept.

You can also add the repository to Blender: Preferences → Get Extensions → Repositories → **+** → Add Remote Repository, URL:

```
https://kayquedeleonai-droid.github.io/makomesh-blender/index.json
```

## Publishing a new version

1. Change the add-on in `modpro/`.
2. Raise `version` in `modpro/blender_manifest.toml` and add a section on top of `CHANGELOG.md`; its first line becomes the update note.
3. Push to `main`.

The workflow in `.github/workflows/publish.yml` builds the zip, creates the GitHub Release and publishes `index.json` on GitHub Pages. The first time, set the Pages source: Settings → Pages → Build and deployment → Source: **GitHub Actions**.

## Layout

- `modpro/`: the add-on (its extension id stays `modpro`, so files and settings from older versions keep working).
- `tools/make_repo.py`: builds the extension repository (`index.json` + zip).
- `tools/*.py`: generators for the theme previews and the sculpt icon concepts.

## License

Mako Mesh is free software under the **GNU General Public License v3.0 or later** (see [LICENSE](LICENSE)), the licence Blender add-ons must use. You may use, study, share and change it; versions you distribute must stay under the same licence and come with their source.
