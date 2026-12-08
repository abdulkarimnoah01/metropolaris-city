"""Build the release package: python tools/make_release.py [--allow-dirty] [--version=X.Y.Z]

Writes release/Metropolaris-<ver>.zip and release/version.json (the manifest the Update button reads: version, zip
name, SHA-256, size, supported Houdini, notes = commit subjects since the previous tag). The zip holds
Install Metropolaris.cmd, Uninstall Metropolaris.cmd, install.ps1, README.md and payload/ (the HDAs in otls/ and h20.5/otls/,
demos/, buildings/, fixtures/, docs/, src/, rules/, the Metropolaris menu, VERSION.json and update_source.txt). Only files
git tracks (or would track) go in, and they must match the last commit (--allow-dirty skips that).

Publish (after the release commit is tagged and pushed):
    gh release create v<ver> release/Metropolaris-<ver>.zip release/version.json --title "Metropolaris <ver>"
Every installed copy then finds it through releases/latest/download/.
"""
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPDATE_SOURCE = "https://github.com/abdulkarimnoah01/metropolaris-city/releases/latest/download/"
# builds: Houdini version (major.minor, or major) -> payload folder whose otls/ holds that build ("" = the top level).
# 22.x uses otls/ (built and tested with 22.0.368); 20.5 has its own build in h20.5/otls (20.5.445); 21.0 is untested.
HOUDINI = {"min": "20.5", "max_exclusive": "23.0", "builds": {"20.5": "h20.5", "22": ""}}
PAYLOAD_DIRS = ("otls", "h20.5", "demos", "src", "buildings", "assets", "fixtures", "docs", "rules", "textures")  # rules: the demos' rules files; textures: the baked street textures (1.35)
PAYLOAD_TOOLS = ("tools/manhattan_plan.py", "tools/manhattan_library.py", "tools/manhattan_buildings.py",
                 "tools/build_manhattan.py", "tools/pack_textures.py")  # docs/MANHATTAN.md rebuilds the Manhattan demo with them


def version():
    text = (ROOT / "tools" / "build_metropolaris.py").read_text(encoding="utf-8")
    return re.search(r"metropolaris_city_(\d+\.\d+)\.hda", text).group(1)


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT)] + list(args), capture_output=True, text=True, check=True).stdout


def payload_files():
    """Tracked files that go into payload/: the folders above, README.md and the tools of the Manhattan guide."""
    tracked = git("ls-files", "--cached", "--others", "--exclude-standard").splitlines()
    return [f for f in tracked if f.split("/")[0] in PAYLOAD_DIRS or f == "README.md" or f in PAYLOAD_TOOLS]


def notes():
    try:
        previous = git("describe", "--tags", "--abbrev=0", "HEAD~1").strip()
        return [s for s in git("log", "--format=%s", previous + "..HEAD").splitlines() if s][:20]
    except subprocess.CalledProcessError:
        return []


def build(out, allow_dirty=False, ver=None):
    """Write the zip and version.json into `out`; returns (zip path, manifest)."""
    ver = ver or version()
    files = payload_files()
    dirty = git("status", "--porcelain", "--", *files, "installer").strip()
    if dirty and not allow_dirty:
        raise SystemExit("These files differ from the last commit (commit them, or pass --allow-dirty):\n" + dirty)
    stage = Path(tempfile.mkdtemp(prefix="metropolaris_release_"))
    try:
        top = stage / ("Metropolaris-" + ver)
        payload = top / "payload"
        for f in files:
            (payload / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / f, payload / f)
        shutil.copy2(ROOT / "installer" / "MainMenuCommon.xml", payload)
        for sub in filter(None, HOUDINI["builds"].values()):  # each build folder is its own Houdini path entry
            (payload / sub).mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "installer" / "MainMenuCommon.xml", payload / sub)
        (payload / "VERSION.json").write_text(json.dumps({"name": "Metropolaris", "version": ver, "houdini": HOUDINI},
                                                         indent=2), encoding="utf-8")
        (payload / "update_source.txt").write_text(UPDATE_SOURCE + "\n", encoding="utf-8")
        for f in ("install.ps1", "Install Metropolaris.cmd", "Uninstall Metropolaris.cmd"):
            shutil.copy2(ROOT / "installer" / f, top / f)
        shutil.copy2(ROOT / "README.md", top)
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        archive = out / ("Metropolaris-%s.zip" % ver)
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(top.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(stage).as_posix())
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    data = archive.read_bytes()
    manifest = {"name": "Metropolaris", "version": ver, "released": datetime.date.today().isoformat(),
                "zip": archive.name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data),
                "houdini": HOUDINI, "notes": notes()}
    (out / "version.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return archive, manifest


if __name__ == "__main__":
    ver = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--version=")), None)  # e.g. a 1.11.1 docs release
    zip_path, info = build(ROOT / "release", allow_dirty="--allow-dirty" in sys.argv, ver=ver)
    print("built %s (%.1f MB), sha256 %s" % (zip_path, info["size"] / 1e6, info["sha256"]))
    print('publish: gh release create v%s "%s" "%s" --title "Metropolaris %s"'
          % (info["version"], zip_path, zip_path.parent / "version.json", info["version"]))
