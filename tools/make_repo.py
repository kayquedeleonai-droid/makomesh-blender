"""Make a Blender extension repository for Mako: a folder with index.json and the zips.

Upload the folder to any static host (GitHub Pages, Netlify, your site). Then:
- users add it in Blender: Preferences → Get Extensions → Repositories → + → Add Remote Repository,
  URL = https://<host>/<folder>/index.json  → Blender itself shows "Update" when a new zip is added;
- and/or put the same URL in Mako → Preferences → Updates & Help → Update address (banner in the panel).

usage: python3 make_repo.py <repo_dir> <zip> [<zip> ...]
"""
import hashlib
import json
import os
import shutil
import sys
import tomllib
import zipfile


def manifest_of(zpath):
    with zipfile.ZipFile(zpath) as z:
        name = next(n for n in z.namelist() if n.endswith("blender_manifest.toml") and n.count("/") <= 1)
        return tomllib.loads(z.read(name).decode("utf-8"))


def entry(zpath, repo_dir):
    m = manifest_of(zpath)
    fname = f"{m['id']}-{m['version']}.zip"
    dst = os.path.join(repo_dir, fname)
    if os.path.abspath(zpath) != os.path.abspath(dst):
        shutil.copyfile(zpath, dst)
    data = open(dst, "rb").read()
    e = {
        "schema_version": m.get("schema_version", "1.0.0"),
        "id": m["id"],
        "name": m["name"],
        "tagline": m.get("tagline", ""),
        "version": m["version"],
        "type": m.get("type", "add-on"),
        "maintainer": m.get("maintainer", ""),
        "license": m.get("license", []),
        "blender_version_min": m.get("blender_version_min", "4.2.0"),
        "website": m.get("website", ""),
        "tags": m.get("tags", []),
        "archive_url": "./" + fname,
        "archive_size": len(data),
        "archive_hash": "sha256:" + hashlib.sha256(data).hexdigest(),
    }
    if "permissions" in m:
        e["permissions"] = m["permissions"]
    if "blender_version_max" in m:
        e["blender_version_max"] = m["blender_version_max"]
    return e


def main(repo_dir, zips):
    os.makedirs(repo_dir, exist_ok=True)
    entries = [entry(z, repo_dir) for z in zips]
    index = {"version": "v1", "blocklist": [], "data": entries}
    with open(os.path.join(repo_dir, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2)
    print("index.json:", ", ".join(f"{e['id']} {e['version']}" for e in entries))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
